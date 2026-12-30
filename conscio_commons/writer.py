"""The single writer. Spec §3 (+ R1, R3, R4).

Any process may try to drain the queue; only the holder of <root>/.writer.lock
(conscio.filelock, non-blocking) does. Order = queue file name (ns timestamp + random).
One git commit per batch with explicit identity, trailers per request.

State (writer-owned, not derived): <root>/state/writer.db
  ledger(id, file_sha, versao, criado)   sha256 of the exact bytes the writer last wrote (R1)
  idem(rid, payload_sha, page_id, versao, ts)   Idempotency-Key -> payload hash (B3)
  kv('writer_head')                       last commit the writer made (B6)
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Literal, overload

from conscio import filelock

from . import config as C
from . import fsafe
from . import page as P
from .errors import CommonsError, ok, warn
from .index import Index

CRASH_ENV = "COMMONS_CRASH_AT"          # test hook: after_file | after_ledger | after_commit


def now_ts() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _crash(point: str) -> None:
    if os.environ.get(CRASH_ENV) == point:
        os._exit(77)


# ── git with an explicit identity (B6) ──────────────────────────────────────
def git_env(root: Path) -> dict:
    home = Path(root) / "state" / "githome"
    home.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"HOME": str(home), "XDG_CONFIG_HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
    return env


def git(root: Path, *args, cwd: Path | None = None, check=True, host_id: str = "local") -> subprocess.CompletedProcess:
    cmd = ["git", "-c", "user.name=conscio-commons", "-c", f"user.email=commons@{host_id}.invalid",
           "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", "-c", f"core.hooksPath={os.devnull}",
           "-c", "core.autocrlf=false", "-c", "core.fsmonitor=false", *args]
    r = subprocess.run(cmd, cwd=str(cwd or Path(root) / "wiki"), env=git_env(root),
                       capture_output=True, text=True)
    if check and r.returncode != 0:
        raise CommonsError("git_failed", f"git {args[0]} failed: {r.stderr.strip()[:300]}")
    return r


def git_commit_exists(root: Path, repo: str, sha: str) -> bool:
    if not Path(repo).is_dir():
        return False
    r = git(root, "cat-file", "-e", f"{sha}^{{commit}}", cwd=Path(repo), check=False)
    return r.returncode == 0


# ── writer state ────────────────────────────────────────────────────────────
@overload
def state_db(root: Path, readonly: Literal[True]) -> sqlite3.Connection | None: ...
@overload
def state_db(root: Path, readonly: Literal[False] = False) -> sqlite3.Connection: ...
def state_db(root: Path, readonly: bool = False) -> sqlite3.Connection | None:
    p = Path(root) / "state" / "writer.db"
    if readonly:
        if not p.exists():
            return None
        db = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True)
        db.execute("PRAGMA busy_timeout=5000")
        return db
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(p)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA busy_timeout=5000")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS ledger (id TEXT PRIMARY KEY, file_sha TEXT NOT NULL,
            versao INTEGER NOT NULL, criado TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS idem (rid TEXT PRIMARY KEY, payload_sha TEXT NOT NULL,
            page_id TEXT, versao INTEGER, ts REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
    """)
    return db


def read_ledger(root: Path) -> dict[str, str]:
    db = state_db(root, readonly=True)
    if db is None:
        return {}
    try:
        return dict(db.execute("SELECT id, file_sha FROM ledger"))
    finally:
        db.close()


class LedgerLookup:
    """dict-like .get(id) over the writer ledger without loading it all (search path)."""

    def __init__(self, root: Path):
        self.db = state_db(root, readonly=True)

    def get(self, pid, default=None):
        if self.db is None:
            return default
        r = self.db.execute("SELECT file_sha FROM ledger WHERE id = ?", (pid,)).fetchone()
        return r[0] if r else default

    def close(self):
        if self.db is not None:
            self.db.close()


def payload_sha(req: dict) -> str:
    body = {k: v for k, v in req.items() if k not in ("request_id", "enqueued", "autor", "autor_rotulo", "autor_ignored")}
    return hashlib.sha256(P.canonical_json(body)).hexdigest()


class GitVerifier:
    """verify_git(repo, sha): the commit exists in a repo listed in commons.yaml (cached per process). F1."""

    def __init__(self, root: Path, repos: dict[str, str]):
        self.root, self.repos, self.cache = Path(root), dict(repos), {}

    def __call__(self, repo: str, sha: str) -> bool:
        k = (repo, sha)
        if k not in self.cache:
            path = self.repos.get(repo)
            self.cache[k] = bool(path) and git_commit_exists(self.root, path, sha)
        return self.cache[k]


class WriterLock:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.fd = None

    def try_acquire(self) -> bool:
        fd = os.open(self.root / ".writer.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            filelock.lock(fd, exclusive=True, nonblocking=True)
        except OSError:
            os.close(fd)
            return False
        self.fd = fd
        fsafe._HELD_LOCKS[os.path.realpath(self.root)] = fd
        return True

    def release(self):
        if self.fd is not None:
            fsafe._HELD_LOCKS.pop(os.path.realpath(self.root), None)
            try:
                filelock.unlock(self.fd)
            finally:
                os.close(self.fd)
                self.fd = None


def init_root(root: Path) -> C.Config:
    root = Path(root)
    for d in ("wiki/decisions", "wiki/rules", "wiki/lessons", "wiki/sessions", "queue/pending",
              "queue/done", "state", "capture", "index"):
        (root / d).mkdir(parents=True, exist_ok=True)
    if not C.path(root).exists():
        C.save(root, C.new(root))
    cfg = C.load(root)
    if not (root / "wiki" / ".git").exists():
        git(root, "init", "-q", "-b", "main", host_id=cfg.host_id)
    state_db(root).close()
    return cfg


class Writer:
    """Drains the queue. Only constructed by a process that holds the lock."""

    def __init__(self, root: Path, lock: WriterLock):
        assert lock.fd is not None
        self.root = Path(root)
        self.wiki = self.root / "wiki"
        self.cfg = C.load(self.root)                 # R4: refuses with loose permissions
        self.db = state_db(self.root)
        self.ledger = dict(self.db.execute("SELECT id, file_sha FROM ledger"))
        self.verify_git = GitVerifier(self.root, self.cfg.repos)

    def close(self):
        self.db.close()

    def g(self, *a, **k):
        return git(self.root, *a, host_id=self.cfg.host_id, **k)

    # ── start-up checks ─────────────────────────────────────────────────
    def check_head(self) -> None:
        r = self.db.execute("SELECT v FROM kv WHERE k='writer_head'").fetchone()
        head = self.g("rev-parse", "-q", "--verify", "HEAD", check=False).stdout.strip()
        if r is None:
            return
        if not head:
            raise CommonsError("wiki_divergente", "wiki has no HEAD but the writer committed before")
        if self.g("merge-base", "--is-ancestor", r[0], head, check=False).returncode != 0:
            raise CommonsError("wiki_divergente",
                               f"wiki HEAD {head[:12]} does not descend from the writer's last commit {r[0][:12]}")

    def open_index(self) -> Index:
        if not (self.root / "index" / "index.db").exists():
            ix = Index(self.root, create=True)
        else:
            try:
                ix = Index(self.root)
            except CommonsError:
                shutil.rmtree(self.root / "index", ignore_errors=True)
                ix = Index(self.root, create=True)
        ix.sync(owners=self.cfg.owners, ledger=self.ledger, n_emissores=self.cfg.n_emissores_regra,
                verify_git=self.verify_git)
        return ix

    def recovery_commit(self) -> str | None:
        """Commit files the writer wrote (sha == ledger) that a crash left uncommitted."""
        st = self.g("status", "--porcelain", "-z", "--untracked-files=all").stdout
        paths = []
        for ent in st.split("\0"):
            if len(ent) < 4:
                continue
            rel = ent[3:]
            if not rel.endswith(".md"):
                continue
            pid = rel[:-3]
            try:
                raw = fsafe.read_bytes(self.wiki, rel)
            except CommonsError:
                continue
            if raw is not None and hashlib.sha256(raw).hexdigest() == self.ledger.get(pid):
                paths.append(rel)
        if not paths:
            return None
        return self._commit(paths, ["Commons-Recovery: uncommitted writer output"], "commons: recovery commit")

    def _commit(self, paths: list[str], trailers: list[str], subject: str) -> str:
        self.g("add", "--", *paths)
        msg = subject + "\n\n" + "\n".join(trailers) + "\n"
        self.g("commit", "-q", "--no-verify", "-m", msg)
        head = self.g("rev-parse", "HEAD").stdout.strip()
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES ('writer_head', ?)", (head,))
        return head

    # ── confidence derivation (B1, C3) ──────────────────────────────────
    def _page_verifiable(self, ix: Index, ref: str) -> tuple[bool, str | None]:
        r = ix.db.execute("SELECT file_sha, conteudo_ok, confianca FROM pages WHERE id = ?", (ref,)).fetchone()
        if r is None or not r["conteudo_ok"] or r["file_sha"] != self.ledger.get(ref):
            return False, None
        try:                                            # F2: judge the live bytes, not the indexed row
            raw = fsafe.read_bytes(self.wiki, ref + ".md")
        except CommonsError:
            return False, None
        if raw is None or hashlib.sha256(raw).hexdigest() != self.ledger.get(ref):
            return False, None
        sup = ix.db.execute("SELECT 1 FROM links l JOIN pages p ON p.id = l.de WHERE l.para = ? "
                            "AND l.tipo = 'substitui' LIMIT 1", (ref,)).fetchone()
        if sup:
            return False, None
        return True, r["confianca"]

    def derive_confianca(self, ix: Index, via: str, decl: dict) -> tuple[str, list[dict]]:
        warnings = []
        if via == "import":
            return "none", warnings
        measured = derived = False
        for ref in decl["evidencia"]:
            kind = P.ref_kind(ref)
            if kind == "page":
                okv, conf = self._page_verifiable(ix, ref)
                if okv:
                    derived = True
                    measured = measured or conf == "measured"
                else:
                    warnings.append(warn("ref_nao_verificavel", "page ref missing, edited outside the "
                                         "writer or superseded; it does not count", ref=ref))
            elif kind == "git":
                m = P.GIT_REF_RE.fullmatch(ref)
                if m is None:
                    warnings.append(warn("ref_nao_verificavel", "git ref malformed", ref=ref))
                    continue
                repo, sha = m.group(1), m.group(2)
                if self.verify_git(repo, sha):
                    measured = True
                else:
                    warnings.append(warn("ref_nao_verificavel", "git ref not resolvable in a repo listed "
                                         "in commons.yaml; it does not count", ref=ref))
            elif kind == "url":
                warnings.append(warn("ref_nao_verificavel", "url: refs are never verifiable", ref=ref))
        conf = "measured" if measured else "derived" if derived else "asserted"
        if "confianca_teto" in decl:
            conf = P.conf_min(conf, decl["confianca_teto"])
        return conf, warnings

    # ── request handling ────────────────────────────────────────────────
    def _current(self, pid: str):
        """(raw bytes or None, Page or None, parse error or None)."""
        raw = fsafe.read_bytes(self.wiki, pid + ".md")
        if raw is None:
            return None, None, None
        try:
            return raw, P.parse(raw, expect_id=pid), None
        except CommonsError as e:
            return raw, None, e

    def _check_supersede(self, ix: Index, pid: str, tipo: str, targets: list[str]) -> None:
        for t in targets:
            if t == pid:
                raise CommonsError("supersede_cycle", "a page cannot supersede itself", field="substitui")
            _, tp, _err = self._current(t)
            if tp is None:
                raise CommonsError("supersede_target_missing", f"substitui target {t!r} does not exist",
                                   field="substitui")
            if tp.tipo != tipo:
                raise CommonsError("supersede_cross_type", f"{t!r} is a {tp.tipo}, not a {tipo}",
                                   field="substitui")
        # cycle: can any target reach pid through existing substitui edges?
        seen, stack = set(), list(targets)
        while stack:
            x = stack.pop()
            if x == pid:
                raise CommonsError("supersede_cycle", f"substitui would create a cycle through {pid!r}",
                                   field="substitui")
            if x in seen:
                continue
            seen.add(x)
            stack += [r[0] for r in ix.db.execute(
                "SELECT para FROM links WHERE de = ? AND tipo = 'substitui'", (x,))]

    def _stamp_origem(self, req: dict, decl: dict) -> str:
        via = req["via"]
        if via == "hook":
            return "tool_result"
        if via == "import":
            return "import"
        if req.get("human"):
            if via != "cli":
                raise CommonsError("origem_not_allowed", "human is stamped only through `commons write --human`")
            return "human"
        if decl["origem"] == "human":
            raise CommonsError("origem_not_allowed", "origem human is only accepted from the CLI with --human",
                               field="origem")
        return decl["origem"]

    def _record(self, pid, raw, versao, criado, rid, psha):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO ledger VALUES (?,?,?,?)",
                            (pid, hashlib.sha256(raw).hexdigest(), versao, criado))
            self.db.execute("INSERT OR REPLACE INTO idem VALUES (?,?,?,?,?)", (rid, psha, pid, versao, time.time()))
        self.ledger[pid] = hashlib.sha256(raw).hexdigest()

    def apply(self, ix: Index, req: dict) -> tuple[dict, str | None]:
        """Returns (envelope, written page id or None)."""
        rid = req.get("request_id")
        if not isinstance(rid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", rid):
            raise CommonsError("bad_field", "request_id must match [A-Za-z0-9_-]{8,80}", field="request_id")
        psha = payload_sha(req)
        r = self.db.execute("SELECT payload_sha, page_id, versao FROM idem WHERE rid = ?", (rid,)).fetchone()
        if r is not None:
            if r[0] != psha:
                raise CommonsError("duplicate_request", "same Idempotency-Key with a different payload",
                                   request_id=rid)
            return ok({"id": r[1], "versao": r[2]},
                      [warn("already_applied", "this request was already applied")]), None
        kind = req.get("kind")
        if kind == "put":
            return self._put(ix, req, rid, psha)
        if kind == "sign":
            return self._sign(ix, req, rid, psha)
        raise CommonsError("bad_field", f"unknown request kind {kind!r}", field="kind")

    def _put(self, ix, req, rid, psha):
        pid = P.check_id(req.get("page_id"))
        via = req.get("via")
        if via not in ("mcp", "cli", "import", "relay"):
            raise CommonsError("bad_field", f"via {via!r} cannot write pages", field="via")
        decl = P.validate_declarado(pid, req.get("declarado"), allow_importado=(via == "import"))
        corpo = P.check_body(req.get("corpo"))
        co, ev = req.get("create_only"), req.get("expected_version")
        if bool(co) == (ev is not None):
            raise CommonsError("precondition_required", "exactly one of create_only or expected_version")
        if ev is not None and (isinstance(ev, bool) or not isinstance(ev, int) or ev < 1):
            raise CommonsError("bad_field", "expected_version must be an int >= 1", field="expected_version")
        autor, rotulo = req.get("autor"), req.get("autor_rotulo")
        if not isinstance(autor, str) or not P.AGENT_RE.fullmatch(autor) or not isinstance(rotulo, str):
            raise CommonsError("unauthorized", "request has no valid agent identity")
        raw, cur, perr = self._current(pid)
        new_sha = P.conteudo_sha256(decl, corpo)
        # crash recovery: the page already carries this request's stamp
        if cur is not None and cur.carimbo and cur.carimbo.get("escrita") == rid:
            if cur.conteudo_sha256() != new_sha:
                raise CommonsError("duplicate_request", "same Idempotency-Key with a different payload",
                                   request_id=rid)
            self._record(pid, raw, cur.carimbo["versao"], cur.carimbo["criado"], rid, psha)
            ix.index_file(pid, owners=self.cfg.owners, ledger=self.ledger)
            return ok({"id": pid, "versao": cur.carimbo["versao"]},
                      [warn("already_applied", "this request was already applied")]), pid
        led = self.db.execute("SELECT versao, criado FROM ledger WHERE id = ?", (pid,)).fetchone()
        if co:
            if raw is not None:
                raise CommonsError("exists", f"{pid} already exists")
            versao, criado = 1, None
        else:
            if raw is None:
                raise CommonsError("not_found", f"{pid} does not exist")
            if cur is None:
                raise CommonsError("current_page_unreadable", f"{pid} does not parse ({perr.code if perr else 'unknown'}); "
                                   "fix or remove it by hand first")
            cur_v = led[0] if led else (cur.carimbo or {}).get("versao", 0)
            if ev != cur_v:
                raise CommonsError("version_mismatch", f"{pid} is at version {cur_v}, not {ev}",
                                   current_versao=cur_v, current_etag=cur.conteudo_sha256(), action="reread")
            versao, criado = cur_v + 1, (led[1] if led else None)
        origem = self._stamp_origem(req, decl)
        tipo = decl["tipo"]
        if origem == "tool_result" and tipo == "rule":
            raise CommonsError("rule_from_tool_result", "a rule never comes from a tool_result")
        if origem == "tool_result" and tipo == "decision":
            raise CommonsError("origem_not_allowed", "a decision cannot come from a tool_result")
        if origem == "import" and tipo != "lesson":
            raise CommonsError("origem_not_allowed", "imports become lessons only")
        self._check_supersede(ix, pid, tipo, decl["substitui"])
        conf, warnings = self.derive_confianca(ix, via, decl)
        if req.get("autor_ignored"):
            warnings.insert(0, warn("autor_ignored", "autor sent by the client was discarded; the writer stamps it"))
        ts = now_ts()
        carimbo = {"autor": autor, "autor_rotulo": rotulo[:120], "via": via, "origem": origem,
                   "confianca": conf, "versao": versao, "criado": criado or ts, "atualizado": ts,
                   "escrita": rid, "conteudo_sha256": new_sha}
        assin = cur.assinatura if (cur is not None and cur.assinatura and cur.conteudo_sha256() == new_sha) else None
        data = P.serialize(decl, corpo, carimbo, assin)
        fsafe._write_atomic(self.root, pid + ".md", data)
        _crash("after_file")
        self._record(pid, data, versao, carimbo["criado"], rid, psha)
        ix.index_file(pid, owners=self.cfg.owners, ledger=self.ledger)
        return ok({"id": pid, "versao": versao, "etag": new_sha, "confianca": conf}, warnings), pid

    def _sign(self, ix, req, rid, psha):
        pid = P.check_id(req.get("page_id"))
        raw, cur, perr = self._current(pid)
        if raw is None:
            raise CommonsError("not_found", f"{pid} does not exist")
        if cur is None:
            raise CommonsError("current_page_unreadable", f"{pid} does not parse ({perr.code if perr else 'unknown'})")
        if cur.tipo != "rule":
            raise CommonsError("bad_field", "only rules are signed", field="page_id")
        if hashlib.sha256(raw).hexdigest() != self.ledger.get(pid):
            raise CommonsError("current_page_unreadable", f"{pid} was edited outside the writer; "
                               "rewrite it through the writer before signing")
        chave, sig, sobre = req.get("chave"), req.get("sig"), req.get("sobre")
        if chave not in self.cfg.owners:
            raise CommonsError("signer_not_owner", "the key is not listed in commons.yaml owners", field="chave")
        csha = cur.conteudo_sha256()
        from .index import verify_sig
        if sobre != csha or not isinstance(sig, str) or not verify_sig(chave, sig, sobre):
            raise CommonsError("signature_invalid", "signature does not verify over the current conteudo_sha256",
                               current_etag=csha)
        led = self.db.execute("SELECT versao, criado FROM ledger WHERE id = ?", (pid,)).fetchone()
        carimbo: dict = dict(cur.carimbo or {})
        carimbo.update({"versao": led[0] + 1, "criado": led[1], "atualizado": now_ts(), "escrita": rid})
        assin = {"chave": chave, "sobre": sobre, "sig": sig, "em": now_ts()}
        data = P.serialize(cur.declarado, cur.corpo, carimbo, assin)
        fsafe._write_atomic(self.root, pid + ".md", data)
        _crash("after_file")
        self._record(pid, data, carimbo["versao"], carimbo["criado"], rid, psha)
        ix.index_file(pid, owners=self.cfg.owners, ledger=self.ledger)
        return ok({"id": pid, "versao": carimbo["versao"], "etag": csha}), pid

    # ── the drain loop ──────────────────────────────────────────────────
    def drain(self) -> int:
        self.check_head()
        ix = self.open_index()
        try:
            self.recovery_commit()
            pend = self.root / "queue" / "pending"
            names = sorted(n for n in os.listdir(pend) if n.endswith(".json"))
            if not names:
                return 0
            results, written, trailers = {}, [], []
            for name in names:
                try:
                    req = json.loads((pend / name).read_bytes())
                    if not isinstance(req, dict):
                        raise ValueError("not an object")
                except (ValueError, OSError) as e:
                    results[name] = CommonsError("bad_request", f"unreadable queue entry: {e}").to_dict()
                    continue
                try:
                    env, pid = self.apply(ix, req)
                except CommonsError as e:
                    env, pid = e.to_dict(), None
                except OSError as e:
                    env, pid = CommonsError("io_error", str(e)).to_dict(), None
                results[name] = env
                if pid is not None:
                    written.append(pid + ".md")
                    trailers.append(f"Commons-Request: {req['request_id']} {pid} v{env['result']['versao']}")
            ix.db.commit()
            _crash("after_ledger")
            commit = None
            if written:
                commit = self._commit(sorted(set(written)), trailers, f"commons: {len(trailers)} write(s)")
            _crash("after_commit")
            with ix.db:
                ix.recompute_derived(owners=self.cfg.owners, ledger=self.ledger,
                                     n_emissores=self.cfg.n_emissores_regra, verify_git=self.verify_git)
            for name, env in results.items():
                if env.get("ok") and commit and not any(w["code"] == "already_applied" for w in env["warnings"]):
                    env["result"]["commit"] = commit
                if env.get("ok"):
                    d = ix.derived(env["result"]["id"])
                    if d and d["estado_regra"] == "proposta" and not any(
                            w["code"] == "already_applied" for w in env["warnings"]):
                        env["warnings"].append(warn("regra_proposta", "rule is proposta until it has enough "
                                                    "distinct emitters and an owner signature",
                                                    faltando=json.loads(ix.db.execute(
                                                        "SELECT faltando FROM derived WHERE id=?",
                                                        (env["result"]["id"],)).fetchone()[0])))
                _queue_write(self.root / "queue" / "done" / name, json.dumps(env, ensure_ascii=False).encode())
                try:
                    os.unlink(pend / name)
                except FileNotFoundError:
                    pass
            return len(results)
        finally:
            ix.close()


def _queue_write(path: Path, data: bytes) -> None:
    """Atomic write of a queue file (queue/, never wiki/)."""
    tmp = path.with_name("." + path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def try_drain(root: Path) -> bool:
    """Drain if the lock is free. Returns False when another process holds it."""
    lk = WriterLock(root)
    if not lk.try_acquire():
        return False
    try:
        w = Writer(root, lk)
        try:
            while w.drain():
                pass
        finally:
            w.close()
    finally:
        lk.release()
    return True
