"""Client side of the Commons (used by the CLI, the MCP server, the importer and tests).

Every method returns the §5.1 envelope: {"ok": true, "result", "warnings"} or
{"ok": false, "error": {...}}. Writes go through the queue and the single writer.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

from . import config as C
from . import fsafe
from . import page as P
from . import writer as W
from .errors import CommonsError, ok
from .index import Index

_STRIPPED = ("autor", "autor_rotulo")


@dataclass
class Identity:
    autor: str          # agent:<uuid>, opaque (C1)
    rotulo: str         # display only

    @classmethod
    def from_storage(cls, storage: str | os.PathLike) -> Identity:
        from conscio.noosphere.identity import load_or_create
        Path(storage).mkdir(parents=True, exist_ok=True)
        ident = load_or_create(storage)
        return cls(f"agent:{ident.instance_id}", ident.label)


def new_request_id() -> str:
    return f"k-{time.time_ns():x}-{secrets.token_hex(6)}"


def _guard(fn):
    def wrap(*a, **k):
        try:
            return fn(*a, **k)
        except CommonsError as e:
            return e.to_dict()
        except OSError as e:
            return CommonsError("io_error", f"{type(e).__name__}: {e}").to_dict()
    wrap.__name__ = fn.__name__
    wrap.__doc__ = fn.__doc__
    return wrap


class Commons:
    def __init__(self, root: str | os.PathLike, identity: Identity | None = None, *, via: str = "cli",
                 human: bool = False):
        self.root = Path(root)
        self.identity = identity            # F4: no default identity; writes without one -> unauthorized
        self.via, self.human = via, human

    def _need_identity(self) -> Identity:
        if self.identity is None:
            raise CommonsError("unauthorized", "no agent identity: pass --storage (the agent's Conscio space)")
        return self.identity

    def _ctx(self, lazy: bool = False) -> dict:
        cfg = C.load(self.root, strict=False)
        return {"owners": cfg.owners, "ledger": W.LedgerLookup(self.root) if lazy else W.read_ledger(self.root),
                "n_emissores": cfg.n_emissores_regra, "verify_git": W.GitVerifier(self.root, cfg.repos)}

    # ── writes ──────────────────────────────────────────────────────────
    def _submit(self, req: dict, wait_s: float | None = None) -> dict:
        C.check_permissions(C.path(self.root))
        rid = req.setdefault("request_id", new_request_id())
        name = f"{time.time_ns():020d}-{secrets.token_hex(4)}.json"
        pend = self.root / "queue" / "pending" / name
        done = self.root / "queue" / "done" / name
        W._queue_write(pend, json.dumps(req, ensure_ascii=False).encode("utf-8"))
        deadline = time.monotonic() + (float(os.environ.get("COMMONS_WRITER_WAIT_S", "60")) if wait_s is None else wait_s)
        delay = 0.002
        while True:
            if done.exists():
                env = json.loads(done.read_bytes())
                done.unlink()
                return env
            try:
                W.try_drain(self.root)
            except CommonsError as e:
                if pend.exists():
                    pend.unlink()
                    return e.to_dict()
            if done.exists():
                continue
            if time.monotonic() > deadline:
                # F11: always give up at the deadline. If the writer already took the request (pending gone,
                # no result), it may still apply it: the retry with the same request_id is answered
                # already_applied, so retrying is safe.
                try:
                    pend.unlink()
                except FileNotFoundError:
                    pass
                return CommonsError("writer_timeout", "the writer did not answer in time; retry with the same "
                                    "request_id", request_id=rid).to_dict()
            time.sleep(delay)
            delay = min(delay * 2, 0.05)

    @_guard
    def write(self, page_id: str, fields: dict, corpo: str, *, create_only: bool = False,
              expected_version: int | None = None, request_id: str | None = None,
              _via: str | None = None) -> dict:
        ident = self._need_identity()
        P.check_id(page_id)
        if not isinstance(fields, dict):
            raise CommonsError("bad_field", "fields must be an object")
        decl = dict(fields)
        ignored = [k for k in _STRIPPED if k in decl]
        for k in ignored:
            decl.pop(k)
        decl.setdefault("commons", P.FORMAT)
        decl.setdefault("id", page_id)
        decl.setdefault("tipo", P.tipo_of(page_id))
        if create_only and expected_version is not None:
            raise CommonsError("precondition_required", "exactly one of create_only or expected_version")
        if not create_only and expected_version is None:
            raise CommonsError("precondition_required", "pass create_only=true or expected_version=N")
        req = {"kind": "put", "page_id": page_id, "declarado": decl, "corpo": corpo,
               "via": _via or self.via, "human": bool(self.human),
               "autor": ident.autor, "autor_rotulo": ident.rotulo,
               "autor_ignored": bool(ignored)}
        if create_only:
            req["create_only"] = True
        else:
            req["expected_version"] = expected_version
        if request_id is not None:
            req["request_id"] = request_id
        return self._submit(req)

    @_guard
    def sign(self, page_id: str, raw_private: bytes, *, request_id: str | None = None) -> dict:
        from conscio.noosphere.keys import public_key_bytes, sign_body
        ident = self._need_identity()
        r = self.read(page_id)
        if not r["ok"]:
            return r
        sobre = r["result"]["etag"]
        sig = base64.b64encode(sign_body(raw_private, sobre.encode("ascii"))).decode()
        chave = "ed25519:" + public_key_bytes(raw_private).hex()
        req = {"kind": "sign", "page_id": page_id, "chave": chave, "sig": sig, "sobre": sobre,
               "via": self.via, "autor": ident.autor}
        if request_id is not None:
            req["request_id"] = request_id
        return self._submit(req)

    # ── reads ───────────────────────────────────────────────────────────
    @_guard
    def read(self, page_id: str) -> dict:
        P.check_id(page_id)
        raw = fsafe.read_bytes(self.root / "wiki", page_id + ".md")
        if raw is None:
            raise CommonsError("not_found", f"{page_id} does not exist")
        pg = P.parse(raw, expect_id=page_id)
        ledger = W.read_ledger(self.root)
        editada = hashlib.sha256(raw).hexdigest() != ledger.get(page_id) or \
            not pg.carimbo or pg.carimbo.get("conteudo_sha256") != pg.conteudo_sha256()
        out = {"id": page_id, "declarado": pg.declarado, "carimbo": pg.carimbo, "assinatura": pg.assinatura,
               "corpo": pg.corpo, "etag": pg.conteudo_sha256(), "editada_fora": editada}
        try:
            ix = Index(self.root, readonly=True)
            try:
                d = ix.derived(page_id)
            finally:
                ix.close()
            out["derivados"] = d
            out["index"] = "ok"
        except CommonsError:
            out["derivados"] = None
            out["index"] = "unavailable"
        if out["derivados"] is not None:
            out["substituida_por"] = out["derivados"]["substituida_por"]
            out["estado_regra"] = out["derivados"]["estado_regra"]
        return ok(out)

    @_guard
    def search(self, q: str, **kw) -> dict:
        ctx = self._ctx(lazy=True)
        try:
            ix = Index(self.root, readonly=True)
            try:
                return ok(ix.search(q, ctx=ctx, **kw))
            finally:
                ix.close()
        finally:
            ctx["ledger"].close()

    @_guard
    def status(self) -> dict:
        pend = self.root / "queue" / "pending"
        names = sorted(n for n in os.listdir(pend) if n.endswith(".json")) if pend.exists() else []
        fila = {"pending": len(names), "mais_antigo": names[0] if names else None}
        try:
            cfg_sha = C.load(self.root, strict=False).sha256
        except CommonsError:
            cfg_sha = None
        try:
            C.check_permissions(C.path(self.root))
            cfg_state = "ok"
        except CommonsError as e:
            cfg_state = e.message
        try:
            ctx = self._ctx()
            ix = Index(self.root, readonly=True)
            try:
                st = ix.status(ctx)
            finally:
                ix.close()
        except CommonsError:
            st = {"pages": None, "index": {"state": "unavailable", "geracao": None},
                  "paginas_invalidas": [], "editadas_fora": [], "links_quebrados": [], "conflitos": [],
                  "regras_propostas": [], "evidencia_degradada": [], "indice_desatualizado": []}
        st["fila"] = fila
        st["config"] = {"sha256": cfg_sha, "state": cfg_state}
        return ok(st)

    @_guard
    def brief(self) -> dict:
        ctx = self._ctx()
        ix = Index(self.root, readonly=True)
        try:
            return ok({"regras": ix.permanent_rules(ctx)})
        finally:
            ix.close()

    # ── maintenance ─────────────────────────────────────────────────────
    @_guard
    def sync(self, wait_s: float = 30) -> dict:
        """Run the writer once (drains the queue, syncs the index with the wiki)."""
        deadline = time.monotonic() + wait_s
        while not W.try_drain(self.root):
            if time.monotonic() > deadline:
                raise CommonsError("writer_timeout", "writer lock busy")
            time.sleep(0.02)
        return ok({"synced": True})

    @_guard
    def rebuild(self, wait_s: float = 120) -> dict:
        import shutil
        deadline = time.monotonic() + wait_s
        while True:
            lk = W.WriterLock(self.root)
            if lk.try_acquire():
                break
            if time.monotonic() > deadline:
                raise CommonsError("writer_timeout", "writer lock busy")
            time.sleep(0.02)
        try:
            cfg = C.load(self.root)
            shutil.rmtree(self.root / "index", ignore_errors=True)
            ix = Index(self.root, create=True)
            try:
                r = ix.sync(owners=cfg.owners, ledger=W.read_ledger(self.root), n_emissores=cfg.n_emissores_regra,
                            verify_git=W.GitVerifier(self.root, cfg.repos))
            finally:
                ix.close()
        finally:
            lk.release()
        return ok(r)
