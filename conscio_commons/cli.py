"""`python -m conscio_commons <cmd>`: CLI over the same envelope as the MCP. Exit 0 on ok, 1 on error."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .errors import CommonsError, ok

# config, writer and api are imported inside main(), after the platform
# refusal: they pull fsafe, whose POSIX-only flags must never load on a
# platform Commons does not support. The console entry point imports this
# module, so nothing above main() may reach fsafe.


def _out(env: dict) -> int:
    sys.stdout.write(json.dumps(env, ensure_ascii=False, indent=1) + "\n")
    return 0 if env.get("ok") else 1


def _cm(a, via="cli"):
    from .api import Commons, Identity
    ident = Identity.from_storage(a.storage) if getattr(a, "storage", None) else None
    return Commons(a.root, ident, via=via, human=bool(getattr(a, "human", False)))


def main(argv=None) -> int:
    if not sys.platform.startswith("linux"):
        return _out(CommonsError(
            "commons_unsupported",
            f"Conscio Commons is Linux only (this platform: {sys.platform})").to_dict())
    from . import config as C
    from . import writer as W
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "capture":
        from .capture import hook_main
        return hook_main(argv[1:])
    if argv and argv[0] == "mcp":
        from .mcp import main as mcp_main
        return mcp_main(argv[1:])
    ap = argparse.ArgumentParser(prog="commons")
    ap.add_argument("--root", required=True)
    ap.add_argument("--storage")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    w = sub.add_parser("write")
    w.add_argument("--id", required=True)
    w.add_argument("--fields", required=True, help="JSON object or @file")
    w.add_argument("--corpo-file", required=True)
    g = w.add_mutually_exclusive_group()
    g.add_argument("--create", action="store_true")
    g.add_argument("--expected-version", type=int)
    w.add_argument("--human", action="store_true")
    w.add_argument("--request-id")
    s = sub.add_parser("sign")
    s.add_argument("--id", required=True)
    s.add_argument("--key-storage", required=True, help="Conscio space holding noosphere_ed25519.key")
    r = sub.add_parser("read")
    r.add_argument("--id", required=True)
    q = sub.add_parser("search")
    q.add_argument("q")
    for f in ("tipo", "tag", "prefixo", "min_confianca", "cursor"):
        q.add_argument(f"--{f.replace('_', '-')}", dest=f)
    q.add_argument("--incluir-substituidas", action="store_true")
    q.add_argument("--limit", type=int, default=20)
    sub.add_parser("status")
    sub.add_parser("brief")
    sub.add_parser("sync")
    sub.add_parser("reindex")
    im = sub.add_parser("import-space")
    im.add_argument("--space", required=True)
    cs = sub.add_parser("cache-sync")
    cs.add_argument("--client", required=True)
    cs.add_argument("--space", required=True)
    ow = sub.add_parser("owner-add")
    ow.add_argument("--key-storage", required=True)
    cl = sub.add_parser("client-set")
    cl.add_argument("--client", required=True)
    cl.add_argument("--sink", choices=["local", "commons"], required=True)
    rp = sub.add_parser("repo-add")
    rp.add_argument("--name", required=True)
    rp.add_argument("--path", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "init":
            cfg = W.init_root(Path(a.root))
            return _out(ok({"root": a.root, "host_id": cfg.host_id}))
        if a.cmd in ("owner-add", "client-set", "repo-add"):
            cfg = C.load(Path(a.root))
            if a.cmd == "owner-add":
                from conscio.noosphere.keys import load_or_create_key, public_key_bytes
                Path(a.key_storage).mkdir(parents=True, exist_ok=True)
                k = "ed25519:" + public_key_bytes(load_or_create_key(a.key_storage)).hex()
                if k not in cfg.owners:
                    cfg.owners.append(k)
            elif a.cmd == "client-set":
                cfg.clients[a.client] = {"sink": a.sink}
            else:
                cfg.repos[a.name] = str(Path(a.path).resolve())
            C.save(Path(a.root), cfg)
            return _out(ok({"config_sha256": C.load(Path(a.root)).sha256}))
        cm = _cm(a)
        if a.cmd == "write":
            fields = json.loads(Path(a.fields[1:]).read_text() if a.fields.startswith("@") else a.fields)
            corpo = Path(a.corpo_file).read_bytes().decode("utf-8")
            return _out(cm.write(a.id, fields, corpo, create_only=a.create, expected_version=a.expected_version,
                                 request_id=a.request_id))
        if a.cmd == "sign":
            from conscio.noosphere.keys import load_or_create_key
            return _out(cm.sign(a.id, load_or_create_key(a.key_storage)))
        if a.cmd == "read":
            return _out(cm.read(a.id))
        if a.cmd == "search":
            kw = {k: getattr(a, k) for k in ("tipo", "tag", "prefixo", "min_confianca", "cursor")
                  if getattr(a, k) is not None}
            return _out(cm.search(a.q, limit=a.limit, incluir_substituidas=a.incluir_substituidas, **kw))
        if a.cmd == "status":
            return _out(cm.status())
        if a.cmd == "brief":
            return _out(cm.brief())
        if a.cmd == "sync":
            return _out(cm.sync())
        if a.cmd == "reindex":
            return _out(cm.rebuild())
        if a.cmd == "import-space":
            from .space_import import import_space
            return _out(ok(import_space(cm, a.space)))
        if a.cmd == "cache-sync":
            from .capture import cache_sync
            return _out(ok(cache_sync(Path(a.root), a.client, Path(a.space))))
    except CommonsError as e:
        return _out(e.to_dict())
    except (OSError, ValueError) as e:
        return _out(CommonsError("bad_request" if isinstance(e, ValueError) else "io_error", str(e)).to_dict())
    return 2
