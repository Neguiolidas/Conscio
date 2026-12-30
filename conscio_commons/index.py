"""Derived search index: SQLite FTS5 (BM25) x2 + RRF. Spec §6, §7.1, §7.2.

Disposable: delete <root>/index/ and rebuild() gives the same results as the
incrementally synced index, score for score (one row per page, update = delete +
insert, removed file = removed row, ties broken by id in UTF-8 byte order).
Derived fields live only here: substituida_por, links, editada_fora, estado_regra,
evidencia_degradada, effective confianca.

editada_fora (R1): the file's sha256 differs from the sha256 of the bytes the writer
last wrote for that page (writer ledger), or the canonical content no longer matches
carimbo.conteudo_sha256. So a hand edit of ONLY the carimbo (autor, confianca, versao)
is caught too. Zero LLM, zero network.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import sqlite3
from pathlib import Path

from . import fsafe
from . import page as P
from .errors import CommonsError

try:
    from conscio.content_store import RRF_K
except Exception:                                   # pragma: no cover
    RRF_K = 60

SCHEMA = 1
W_TITULO, W_CORPO, W_TAGS = 5.0, 1.0, 3.0
LEG_DEPTH = 200
MAX_Q = 512
MAX_TERMS = 32
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)
_LINK_RE = re.compile(r"\[\[([^\]|\n]{1,600})(?:\|[^\]\n]*)?\]\]")
_FENCE_RE = re.compile(r"^(```|~~~)", re.MULTILINE)


def body_links(corpo: str) -> list[str]:
    """[[id]] and [[id|text]] outside fenced code blocks and inline code."""
    out, in_fence = [], False
    for line in corpo.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        for m in _LINK_RE.finditer(line):
            t = m.group(1).strip()
            if P.PAGE_ID_RE.fullmatch(t) and t not in out:
                out.append(t)
    return out


def _tri_tokenizer(db) -> str:
    try:
        db.execute("CREATE VIRTUAL TABLE temp._p USING fts5(a, tokenize='trigram remove_diacritics 1')")
        db.execute("DROP TABLE temp._p")
        return "trigram remove_diacritics 1"
    except sqlite3.OperationalError:
        return "trigram"


def emitter_of(ref: str, pages: dict, verify_git=None) -> tuple[tuple[str, str], bool] | None:
    """(emitter key, is_tool_result) for a ref, or None when it cannot count.

    F1: a git ref counts only when verify_git(repo, sha) confirms the commit exists in a repo listed in
    commons.yaml. Without a verifier, git refs never count."""
    kind = P.ref_kind(ref)
    if kind == "page":
        row = pages.get(ref)
        if row is None or row["editada_fora"] or not row["autor"]:
            return None
        return ("agent", row["autor"]), row["origem"] == "tool_result"
    if kind == "git":
        m = P.GIT_REF_RE.fullmatch(ref)
        if m is None or verify_git is None or not verify_git(m.group(1), m.group(2)):
            return None
        return ("repo", m.group(1)), False
    if kind == "url":
        m = re.match(r"^url:https://(?:[^@/?#]*@)?([^/:?#]+)", ref)  # prefix parse, not validation
        return ("host", (m.group(1) if m else "").lower()), False
    if kind == "relay":
        return ("relay", ref[6:]), False
    hm = P.HUMAN_REF_RE.fullmatch(ref)
    return ("human", hm.group(1) if hm else ref), False


class Index:
    def __init__(self, root: Path, *, create: bool = False, readonly: bool = False):
        self.root = Path(root)
        self.path = self.root / "index" / "index.db"
        if not self.path.exists() and not create:
            raise CommonsError("index_unavailable", "index is missing; the writer or `commons reindex` rebuilds it")
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if readonly:
                self.db = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
            else:
                self.db = sqlite3.connect(self.path)
                self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA busy_timeout=5000")
            self.db.row_factory = sqlite3.Row
            if create:
                self._schema()
            g = self.db.execute("SELECT v FROM meta WHERE k='geracao'").fetchone()
            if g is None:
                raise sqlite3.DatabaseError("no meta")
            self.geracao = g[0]
        except sqlite3.DatabaseError as e:
            raise CommonsError("index_unavailable", f"index unreadable: {e}") from None

    def close(self):
        self.db.close()

    def _schema(self):
        tri = _tri_tokenizer(self.db)
        self.db.executescript(f"""
            CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS pages (
                rid INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, file_sha TEXT, mtime_ns INTEGER, size INTEGER,
                tipo TEXT, titulo TEXT, tags TEXT, decl TEXT, carimbo TEXT, assin TEXT,
                conteudo_ok INTEGER, sig_ok INTEGER, autor TEXT, origem TEXT, confianca TEXT,
                versao INTEGER, atualizado TEXT, corpo_head TEXT);
            CREATE TABLE IF NOT EXISTS invalid (id TEXT PRIMARY KEY, code TEXT, detalhe TEXT,
                mtime_ns INTEGER, size INTEGER);
            CREATE TABLE IF NOT EXISTS links (de TEXT, para TEXT, tipo TEXT, PRIMARY KEY (de, para, tipo));
            CREATE INDEX IF NOT EXISTS ix_links_para ON links(para, tipo);
            CREATE TABLE IF NOT EXISTS derived (id TEXT PRIMARY KEY, substituida_por TEXT,
                editada_fora INTEGER, estado_regra TEXT, faltando TEXT, evidencia_degradada INTEGER,
                confianca_ef TEXT);
            CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(id UNINDEXED, titulo, corpo, tags,
                tokenize='porter unicode61 remove_diacritics 2');
            CREATE VIRTUAL TABLE IF NOT EXISTS fts_tri USING fts5(id UNINDEXED, titulo, corpo,
                tokenize='{tri}');
        """)
        self.db.execute("INSERT OR IGNORE INTO meta VALUES ('schema', ?)", (str(SCHEMA),))
        self.db.execute("INSERT OR IGNORE INTO meta VALUES ('geracao', ?)", (secrets.token_hex(6),))
        self.db.execute("INSERT OR REPLACE INTO meta VALUES ('tri', ?)", (tri,))
        self.db.commit()

    # ── maintenance (writer only) ─────────────────────────────────────────
    def _drop(self, pid: str):
        r = self.db.execute("SELECT rid FROM pages WHERE id = ?", (pid,)).fetchone()
        if r is not None:                     # fts rows share the page's rowid: no full scan on delete
            for t in ("fts", "fts_tri"):
                self.db.execute(f"DELETE FROM {t} WHERE rowid = ?", (r[0],))  # nosec B608  # nosemgrep
        for t in ("pages", "invalid", "derived"):
            self.db.execute(f"DELETE FROM {t} WHERE id = ?", (pid,))  # nosec B608  # nosemgrep
        self.db.execute("DELETE FROM links WHERE de = ?", (pid,))

    def _put_invalid(self, pid, code, detalhe, st):
        # F3: never echo page content or offending values into status; code + field name only
        self.db.execute("INSERT OR REPLACE INTO invalid VALUES (?,?,?,?,?)",
                        (pid, code, detalhe, st[0], st[1]))

    def index_file(self, pid: str, *, owners: list[str], ledger: dict[str, str]) -> None:
        """(Re)index one page id from the wiki. Never raises on a bad page."""
        wiki = self.root / "wiki"
        self._drop(pid)
        f = wiki / (pid + ".md")
        try:
            st = os.lstat(f)
            stt = (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            return
        try:
            raw = fsafe.read_bytes(wiki, pid + ".md")
            if raw is None:
                return
            pg = P.parse(raw, expect_id=pid)
        except CommonsError as e:
            self._put_invalid(pid, e.code, f"field={e.field}" if e.field else "", stt)
            return
        except OSError as e:
            self._put_invalid(pid, "io_error", type(e).__name__, stt)
            return
        c = pg.carimbo or {}
        csha = pg.conteudo_sha256()
        conteudo_ok = int(bool(c) and c.get("conteudo_sha256") == csha)
        sig_ok = int(_sig_ok(pg, csha, owners))
        cur = self.db.execute(
            "INSERT INTO pages (id, file_sha, mtime_ns, size, tipo, titulo, tags, decl, carimbo, assin, "
            "conteudo_ok, sig_ok, autor, origem, confianca, versao, atualizado, corpo_head) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, pg.raw_sha256, stt[0], stt[1], pg.tipo, pg.declarado["titulo"],
             json.dumps(pg.declarado["tags"], ensure_ascii=False), json.dumps(pg.declarado, ensure_ascii=False),
             json.dumps(pg.carimbo, ensure_ascii=False) if pg.carimbo else None,
             json.dumps(pg.assinatura, ensure_ascii=False) if pg.assinatura else None,
             conteudo_ok, sig_ok, c.get("autor"), c.get("origem"), c.get("confianca"),
             c.get("versao", 0), c.get("atualizado", ""), pg.corpo[:400]))
        rid = cur.lastrowid
        self.db.execute("INSERT INTO fts (rowid, id, titulo, corpo, tags) VALUES (?,?,?,?,?)",
                        (rid, pid, pg.declarado["titulo"], pg.corpo, " ".join(pg.declarado["tags"])))
        self.db.execute("INSERT INTO fts_tri (rowid, id, titulo, corpo) VALUES (?,?,?,?)",
                        (rid, pid, pg.declarado["titulo"], pg.corpo))
        for r in pg.declarado["evidencia"]:
            if P.ref_kind(r) == "page":
                self.db.execute("INSERT OR IGNORE INTO links VALUES (?,?,'evidencia')", (pid, r))
        for r in pg.declarado["substitui"]:
            self.db.execute("INSERT OR IGNORE INTO links VALUES (?,?,'substitui')", (pid, r))
        for r in body_links(pg.corpo):
            self.db.execute("INSERT OR IGNORE INTO links VALUES (?,?,'corpo')", (pid, r))

    def sync(self, *, owners: list[str], ledger: dict[str, str], n_emissores: int = 2, verify_git=None) -> dict:
        """Bring the index in line with the wiki (changed files by mtime+size), then recompute derived."""
        wiki = self.root / "wiki"
        known = {r[0]: (r[1], r[2]) for r in self.db.execute("SELECT id, mtime_ns, size FROM pages")}
        known.update({r[0]: (r[1], r[2]) for r in self.db.execute("SELECT id, mtime_ns, size FROM invalid")})
        seen, changed = set(), 0
        with self.db:
            for pid, rel, kind in fsafe.walk_pages(wiki):
                seen.add(pid)
                try:
                    st = os.lstat(wiki / rel)
                except FileNotFoundError:
                    continue
                stt = (st.st_mtime_ns, st.st_size)
                if kind == "symlink":
                    if known.get(pid) != stt:
                        self._drop(pid)
                        self._put_invalid(pid, "symlink_refused", "", stt)
                        changed += 1
                    continue
                try:
                    P.check_id(pid)
                except CommonsError as e:
                    if known.get(pid) != stt:
                        self._drop(pid)
                        self._put_invalid(pid, e.code, "", stt)
                        changed += 1
                    continue
                if known.get(pid) == stt:
                    continue
                self.index_file(pid, owners=owners, ledger=ledger)
                changed += 1
            for pid in set(known) - seen:
                self._drop(pid)
                changed += 1
            self.recompute_derived(owners=owners, ledger=ledger, n_emissores=n_emissores, verify_git=verify_git)
        return {"changed": changed, "pages": self.count()}

    def count(self) -> int:
        return self.db.execute("SELECT count(*) FROM pages").fetchone()[0]

    def page_rows(self, ledger: dict[str, str], *, ids=None, fresh: bool = False, owners=None) -> dict:
        """Rows for derivation. fresh=True rehashes each file now (F2): a file changed after it was indexed
        is judged by its live bytes, never by the stale row. Live bytes equal to the writer's ledger are
        re-parsed (stale index, genuine stamp); anything else is editada_fora."""
        sql = ("SELECT id, file_sha, conteudo_ok, autor, origem, confianca, tipo, decl, sig_ok, carimbo FROM pages")
        if ids is not None:
            ids = sorted(set(ids))
            rs = []
            for k in range(0, len(ids), 500):
                part = ids[k:k + 500]
                rs += self.db.execute(sql + f" WHERE id IN ({','.join('?' * len(part))})", part).fetchall()  # nosemgrep - placeholders only, values bound
        else:
            rs = self.db.execute(sql).fetchall()
        rows = {}
        for r in rs:
            pid = r["id"]
            row = {"tipo": r["tipo"], "decl": json.loads(r["decl"]), "sig_ok": r["sig_ok"],
                   "autor": r["autor"], "origem": r["origem"], "confianca": r["confianca"],
                   "conteudo_ok": r["conteudo_ok"], "stale_index": False}
            ed = (r["file_sha"] != ledger.get(pid)) or not r["conteudo_ok"]
            if fresh:
                try:
                    raw = fsafe.read_bytes(self.root / "wiki", pid + ".md")
                except CommonsError:
                    raw = None
                if raw is None:
                    continue                                    # gone or now a symlink: not a page any more
                sha = hashlib.sha256(raw).hexdigest()
                if sha != r["file_sha"]:
                    row["stale_index"] = True
                    ed = sha != ledger.get(pid)
                    if not ed:
                        try:
                            pg = P.parse(raw, expect_id=pid)
                            c = pg.carimbo or {}
                            row.update({"decl": pg.declarado, "autor": c.get("autor"), "origem": c.get("origem"),
                                        "confianca": c.get("confianca"), "tipo": pg.tipo,
                                        "sig_ok": int(_sig_ok(pg, pg.conteudo_sha256(), owners or []))})
                        except CommonsError:
                            continue
            row["editada_fora"] = ed
            if ed:
                row.update({"autor": None, "origem": None, "confianca": "none"})
            elif not row["confianca"]:
                row["confianca"] = "none"
            rows[pid] = row
        return rows

    def supersessions(self, rows) -> dict[str, list[str]]:
        sup: dict[str, list[str]] = {}
        for de, para in self.db.execute("SELECT de, para FROM links WHERE tipo='substitui' ORDER BY de"):
            if de in rows:
                sup.setdefault(para, []).append(de)
        return sup

    @staticmethod
    def compute(rows, sup, *, n_emissores: int, verify_git=None, only=None) -> dict:
        out = {}
        for pid, r in rows.items():
            if only is not None and pid not in only:
                continue
            degr = any(P.ref_kind(ref) == "page" and ref in rows and (rows[ref]["editada_fora"] or sup.get(ref))
                       for ref in r["decl"]["evidencia"])
            estado, falt = (None, [])
            if r["tipo"] == "rule":
                estado, falt = rule_state(r, r["decl"], rows, n_emissores, verify_git)
            out[pid] = {"substituida_por": sorted(sup.get(pid, [])), "editada_fora": r["editada_fora"],
                        "estado_regra": estado, "faltando": falt, "evidencia_degradada": degr,
                        "confianca": r["confianca"], "stale_index": r["stale_index"]}
        return out

    def recompute_derived(self, *, owners, ledger, n_emissores: int = 2, verify_git=None) -> None:
        rows = self.page_rows(ledger)
        der = self.compute(rows, self.supersessions(rows), n_emissores=n_emissores, verify_git=verify_git)
        self.db.execute("DELETE FROM derived")
        for pid, d in der.items():
            self.db.execute("INSERT INTO derived VALUES (?,?,?,?,?,?,?)",
                            (pid, json.dumps(d["substituida_por"]), int(d["editada_fora"]), d["estado_regra"],
                             json.dumps(d["faltando"]), int(d["evidencia_degradada"]), d["confianca"]))

    # ── reads ─────────────────────────────────────────────────────────────
    def derived(self, pid: str) -> dict | None:
        r = self.db.execute("SELECT * FROM derived WHERE id = ?", (pid,)).fetchone()
        if r is None:
            return None
        links = [{"para": a, "tipo": b} for a, b in
                 self.db.execute("SELECT para, tipo FROM links WHERE de = ? ORDER BY tipo, para", (pid,))]
        return {"substituida_por": json.loads(r["substituida_por"]), "editada_fora": bool(r["editada_fora"]),
                "estado_regra": r["estado_regra"], "evidencia_degradada": bool(r["evidencia_degradada"]),
                "confianca_efetiva": r["confianca_ef"], "links": links}

    def fresh_derived(self, ctx: dict) -> dict:
        """Derived fields recomputed from LIVE file bytes for every page (F2; status and brief)."""
        rows = self.page_rows(ctx["ledger"], fresh=True, owners=ctx["owners"])
        return self.compute(rows, self.supersessions(rows), n_emissores=ctx["n_emissores"],
                            verify_git=ctx.get("verify_git"))

    def status(self, ctx: dict) -> dict:
        db = self.db
        der = self.fresh_derived(ctx)
        inval = [{"id": a, "code": b, "detalhe": c} for a, b, c in
                 db.execute("SELECT id, code, detalhe FROM invalid ORDER BY id")]
        broken = [{"de": a, "para": b} for a, b in db.execute(
            "SELECT DISTINCT l.de, l.para FROM links l LEFT JOIN pages p ON p.id = l.para "
            "WHERE p.id IS NULL ORDER BY l.de, l.para")]
        confl = []
        for alvo, por in db.execute("SELECT para, group_concat(de, ' ') FROM (SELECT para, de FROM links "
                                    "WHERE tipo='substitui' ORDER BY para, de) GROUP BY para HAVING count(*) > 1"):
            confl.append({"alvo": alvo, "por": sorted(por.split(" "))})
        ids = sorted(der)
        tri = db.execute("SELECT v FROM meta WHERE k='tri'").fetchone()[0]
        return {"pages": len(der), "index": {"state": "ok", "geracao": self.geracao, "trigram": tri},
                "paginas_invalidas": inval,
                "editadas_fora": [i for i in ids if der[i]["editada_fora"]],
                "links_quebrados": broken, "conflitos": confl,
                "regras_propostas": [{"id": i, "faltando": der[i]["faltando"]} for i in ids
                                     if der[i]["estado_regra"] == "proposta"],
                "evidencia_degradada": [i for i in ids if der[i]["evidencia_degradada"]],
                "indice_desatualizado": [i for i in ids if der[i]["stale_index"]]}

    def permanent_rules(self, ctx: dict) -> list[str]:
        """The v4.13 brief stub: permanent, non-superseded, not-edited rules, judged on live bytes (F2)."""
        der = self.fresh_derived(ctx)
        return sorted(i for i, d in der.items() if d["estado_regra"] == "permanente"
                      and not d["substituida_por"] and not d["editada_fora"])

    @staticmethod
    def terms(query: str) -> list[str]:
        if not isinstance(query, str) or len(query) > MAX_Q:
            raise CommonsError("too_large", f"q must be a string of at most {MAX_Q} chars", field="q")
        t = _TOKEN_RE.findall(query)
        if len(t) > MAX_TERMS:
            raise CommonsError("too_large", f"q has {len(t)} terms, max {MAX_TERMS}", field="q")
        return t

    @staticmethod
    def _match(terms) -> str:
        return " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)

    def _filters(self, tipo, tag, prefixo, min_confianca, incluir_substituidas):
        sql, args = [], []
        if tipo is not None:
            if tipo not in P.TIPOS:
                raise CommonsError("bad_field", f"tipo must be one of {sorted(P.TIPOS)}", field="tipo")
            sql.append("p.tipo = ?"); args.append(tipo)
        if tag is not None:
            sql.append("EXISTS (SELECT 1 FROM json_each(p.tags) WHERE value = ?)"); args.append(tag)
        if prefixo is not None:
            if not isinstance(prefixo, str) or len(prefixo) > 600:
                raise CommonsError("bad_field", "bad prefixo", field="prefixo")
            sql.append("substr(p.id, 1, ?) = ?"); args += [len(prefixo), prefixo]
        if min_confianca is not None:
            if min_confianca not in P.CONFIANCAS:
                raise CommonsError("bad_confianca", f"min_confianca must be one of {P.CONFIANCAS}",
                                   field="min_confianca")
            allowed = P.CONFIANCAS[:P.CONFIANCAS.index(min_confianca) + 1]
            sql.append(f"d.confianca_ef IN ({','.join('?' * len(allowed))})"); args += list(allowed)
        if not incluir_substituidas:
            sql.append("d.substituida_por = '[]'")
        return ("AND " + " AND ".join(sql)) if sql else "", args

    def search(self, q: str, *, tipo=None, tag=None, prefixo=None, min_confianca=None,
               incluir_substituidas=False, limit=20, cursor=None, ctx: dict | None = None) -> dict:
        terms = self.terms(q)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise CommonsError("bad_field", "limit must be 1-100", field="limit")
        fsql, fargs = self._filters(tipo, tag, prefixo, min_confianca, incluir_substituidas)
        qkey = hashlib.sha256(P.canonical_json([q, tipo, tag, prefixo, min_confianca,
                                                bool(incluir_substituidas)])).hexdigest()[:16]
        after = None
        if cursor is not None:
            try:
                c = json.loads(base64.urlsafe_b64decode(cursor.encode()))
                after = (float(c["s"]), str(c["i"]))
                g, ck = c["g"], c["q"]
            except Exception:
                raise CommonsError("bad_field", "bad cursor", field="cursor") from None
            if g != self.geracao:
                raise CommonsError("cursor_expired", "cursor from another index generation")
            if ck != qkey:
                raise CommonsError("bad_field", "cursor belongs to another query", field="cursor")
        if not terms:
            return {"hits": [], "next_cursor": None, "truncated": False}
        base = "JOIN pages p ON p.rid = f.rowid JOIN derived d ON d.id = p.id"
        legs = [[r[0] for r in self.db.execute(
            f"SELECT p.id FROM fts f {base} WHERE fts MATCH ? {fsql} "  # nosec B608  # nosemgrep
            f"ORDER BY bm25(fts, 0, ?, ?, ?) ASC, p.id ASC LIMIT ?",
            [self._match(terms), *fargs, W_TITULO, W_CORPO, W_TAGS, LEG_DEPTH])]]
        long_terms = [t for t in terms if len(t) >= 3]
        if long_terms:
            legs.append([r[0] for r in self.db.execute(
                f"SELECT p.id FROM fts_tri f {base} WHERE fts_tri MATCH ? {fsql} "  # nosec B608  # nosemgrep
                f"ORDER BY bm25(fts_tri, 0, ?, ?) ASC, p.id ASC LIMIT ?",
                [self._match(long_terms), *fargs, W_TITULO, W_CORPO, LEG_DEPTH])])
        scores: dict[str, float] = {}
        for leg in legs:
            for rank, pid in enumerate(leg):
                scores[pid] = scores.get(pid, 0.0) + 1.0 / (RRF_K + rank + 1)
        fused = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        if after is not None:
            fused = [kv for kv in fused if (-kv[1], kv[0]) > (-after[0], after[1])]
        page_ = fused[:limit]
        live = None
        if ctx is not None:                     # F2: flags on hits come from live bytes, not the stale row
            hit_ids = [pid for pid, _ in page_]
            live = self.page_rows(ctx["ledger"], ids=hit_ids, fresh=True, owners=ctx["owners"])
            refs = {ref for pid in hit_ids if pid in live and live[pid]["tipo"] == "rule"
                    for ref in live[pid]["decl"]["evidencia"] if P.ref_kind(ref) == "page"}
            if refs - set(live):
                live.update(self.page_rows(ctx["ledger"], ids=refs - set(live), fresh=True, owners=ctx["owners"]))
        hits = []
        m = self._match(terms)
        for pid, sc in page_:
            r = self.db.execute("SELECT p.titulo, p.tipo, p.versao, d.confianca_ef, d.substituida_por, "
                                "d.editada_fora, d.estado_regra, p.corpo_head FROM pages p JOIN derived d "
                                "ON d.id = p.id WHERE p.id = ?", (pid,)).fetchone()
            sn = self.db.execute("SELECT snippet(fts, 2, '[', ']', '…', 12) FROM fts WHERE fts MATCH ? AND rowid = "
                                 "(SELECT rid FROM pages WHERE id = ?)", (m, pid)).fetchone()
            snippet = (sn[0] if sn and sn[0] else r["corpo_head"][:160])
            h = {"id": pid, "titulo": r["titulo"], "tipo": r["tipo"], "score": sc, "snippet": snippet,
                 "confianca": r["confianca_ef"], "versao": r["versao"],
                 "substituida_por": json.loads(r["substituida_por"]), "editada_fora": bool(r["editada_fora"]),
                 "stale_index": False}
            if r["tipo"] == "rule":
                h["estado_regra"] = r["estado_regra"]
            if live is not None:
                lr = live.get(pid)
                if lr is None:                  # file gone or became a symlink since indexing
                    h.update({"editada_fora": True, "confianca": "none", "stale_index": True})
                    if r["tipo"] == "rule":
                        h["estado_regra"] = "proposta"
                else:
                    assert lr is not None and ctx is not None
                    h.update({"editada_fora": lr["editada_fora"], "confianca": lr["confianca"],
                              "stale_index": lr["stale_index"]})
                    if r["tipo"] == "rule":
                        h["estado_regra"] = rule_state(lr, lr["decl"], live, ctx["n_emissores"],
                                                       ctx.get("verify_git"))[0]
            hits.append(h)
        nxt = None
        if len(fused) > limit:
            last = page_[-1]
            nxt = base64.urlsafe_b64encode(P.canonical_json(
                {"o": "rrf", "s": repr(last[1]), "i": last[0], "g": self.geracao, "q": qkey})).decode()
        # F5: a leg that hit LEG_DEPTH may have dropped matches nobody can page to; say so
        return {"hits": hits, "next_cursor": nxt, "truncated": any(len(l) >= LEG_DEPTH for l in legs)}


def _sig_ok(pg: P.Page, csha: str, owners: list[str]) -> bool:
    a = pg.assinatura
    if not a or a.get("sobre") != csha or a.get("chave") not in owners:
        return False
    return verify_sig(a["chave"], a["sig"], csha)


def verify_sig(chave: str, sig_b64: str, sobre: str) -> bool:
    from conscio.noosphere.keys import verify_signature
    try:
        sig = base64.b64decode(sig_b64, validate=True)
        pub = bytes.fromhex(chave.split(":", 1)[1])
    except Exception:
        return False
    return verify_signature(pub, sig, sobre.encode("ascii"))


def rule_state(r: dict, decl: dict, rows: dict, n: int, verify_git=None) -> tuple[str, list[str]]:
    """§2.4: permanente needs origem != tool_result, N distinct emitters (one not from
    tool_result, edited-outside pages never count), and a valid owner signature."""
    falt = []
    if r["editada_fora"]:
        falt.append("editada_fora")
    if r["origem"] == "tool_result":
        falt.append("origem")
    em, non_tool = set(), False
    for ref in decl["evidencia"]:
        e = emitter_of(ref, rows, verify_git)
        if e is None:
            continue
        em.add(e[0])
        non_tool = non_tool or not e[1]
    if len(em) < n or not non_tool:
        falt.append("emissores")
    if not r["sig_ok"]:
        falt.append("assinatura")
    return ("permanente" if not falt else "proposta"), falt
