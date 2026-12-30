"""Single capture per client + local space as a cache. Spec §4 (+ R3).

The alternative hook REPLACES the deepminer PostToolUse/PostToolUseFailure entries
(hooks.example.json); it does not add to them. It reuses Conscio's own handler
(conscio_deepminer.on_tool + conscio.obsstore), so the record is byte-for-byte the
same shape the stock hook writes; only the destination changes:

  sink: local    -> <space>/obs.db                       (as today)
  sink: commons  -> <root>/capture/<client>/obs.db ONLY  (the space gets nothing)

R3: capture is a per-client SQLite append OUTSIDE the writer lock (SQLite
serializes concurrent appends); the single writer only serves wiki/.
`cache-sync` rebuilds <space>/obs.db from capture/<client>: delete + resync = same rows.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

from conscio import obsstore

from . import config as C
from .errors import CommonsError

_CLIENT = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DEEPMINER = None


def deepminer():
    global _DEEPMINER
    if _DEEPMINER is None:
        import conscio
        p = Path(conscio.__file__).parent / "integrations" / "claude_code" / "assets" / "hooks" / "conscio_deepminer.py"
        spec = importlib.util.spec_from_file_location("conscio_deepminer_for_commons", p)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load deepminer hook from {p}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _DEEPMINER = mod
    return _DEEPMINER


def _plain_dir(p: Path) -> None:
    """Create p (and parents under root) refusing symlinks anywhere."""
    p.mkdir(parents=True, exist_ok=True)
    st = os.lstat(p)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise CommonsError("symlink_refused", f"{p} is not a plain directory")


def capture_dir(root: Path, client: str) -> Path:
    if not _CLIENT.fullmatch(client or ""):
        raise CommonsError("bad_field", f"bad client name {client!r}", field="client")
    base = Path(root) / "capture"
    _plain_dir(base)
    d = base / client
    _plain_dir(d)
    db = d / "obs.db"
    if db.is_symlink():
        raise CommonsError("symlink_refused", f"{db} is a symlink")
    if os.path.realpath(d) != os.path.join(os.path.realpath(base), client):
        raise CommonsError("symlink_refused", f"{d} resolves outside capture/")
    return d


EVENTS = ("post-tool-use", "post-tool-use-failure", "pre-compact", "post-compact",
          "session-start")


def sink_dir(root: Path, client: str, space: Path | None) -> tuple[str, Path]:
    cfg = C.load(Path(root))
    sink = cfg.sink(client)
    if sink == "commons":
        return sink, capture_dir(root, client)
    if space is None:
        raise CommonsError("bad_field", "sink local needs --space", field="space")
    Path(space).mkdir(parents=True, exist_ok=True)
    return sink, Path(space)


def on_event(root: Path, client: str, event: str, payload: dict, *, space: Path | None = None) -> str:
    """Route every deepminer event that WRITES obs.db (tool calls and both compaction events) to the
    client's single sink, so cache-sync never drops compaction records."""
    if event not in EVENTS:
        raise CommonsError("bad_field", f"unknown event {event!r}", field="event")
    sink, dest = sink_dir(root, client, space)
    if event == "session-start":
        dm = deepminer()
        conn = obsstore.connect(dest / "obs.db")
        try:
            obsstore.prune(conn, max_age_days=dm.RETENTION_DAYS,
                           max_bytes=dm.RETENTION_BYTES)
        finally:
            conn.close()
        return sink
    deepminer()._HANDLERS[event](payload, obsstore, dest)
    return sink


def on_tool(root: Path, client: str, payload: dict, *, failed: bool = False,
            space: Path | None = None) -> str:
    """Record one tool call at the client's single sink. Returns 'commons' or 'local'."""
    cfg = C.load(Path(root))
    sink = cfg.sink(client)
    if sink == "commons":
        dest = capture_dir(root, client)
    else:
        if space is None:
            raise CommonsError("bad_field", "sink local needs --space", field="space")
        dest = Path(space)
        dest.mkdir(parents=True, exist_ok=True)
    deepminer().on_tool(payload, obsstore, dest, failed=failed)
    return sink


def _rows(db_path: Path):
    conn = obsstore.connect(db_path)
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM observations ORDER BY id")]
        for i in ids:
            row = obsstore.read_observation(conn, i)
            if row is not None:
                yield row
    finally:
        conn.close()


def _full_rows(db_path: Path) -> list[tuple]:
    """Every stored column except the local id: the foreign-row check must
    not pass on a hand-picked subset of fields."""
    conn = obsstore.connect(db_path)
    try:
        return conn.execute(
            "SELECT tool, project, agent, session_id, ts, in_h, out_h, in_n, out_n,"
            " truncated FROM observations ORDER BY id").fetchall()
    finally:
        conn.close()


def _full_rows_with_id(db_path: Path) -> list[tuple]:
    conn = obsstore.connect(db_path)
    try:
        return conn.execute(
            "SELECT id, tool, project, agent, session_id, ts, in_h, out_h, in_n,"
            " out_n, truncated FROM observations ORDER BY id").fetchall()
    finally:
        conn.close()


def _full_rows_snapshot(db_path: Path) -> list[tuple]:
    """Read via a copy so checking never touches live -wal/-shm sidecars."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        snap = Path(td) / "obs.db"
        shutil.copyfile(db_path, snap)
        for sfx in ("-wal", "-shm"):
            side = Path(str(db_path) + sfx)
            if side.is_file():
                shutil.copyfile(side, str(snap) + sfx)
        return _full_rows_with_id(snap)


BINDING = ".obs.db.commons-binding.json"


def _check_binding(space: Path, root: Path, client: str) -> dict:
    mark = space / BINDING
    if not mark.is_file():
        return {}
    try:
        bound = json.loads(mark.read_text())
    except (OSError, ValueError):
        bound = {}
    if not isinstance(bound, dict):
        bound = {}
    if bound.get("client") != client or bound.get("root") != str(Path(root).resolve()):
        raise CommonsError("exists",
                           f"{space} is bound to client {bound.get('client')!r} of "
                           f"{bound.get('root')!r}, not {client!r} of {root}; refusing "
                           "to replace its cache", field="client")
    return bound


def cache_sync(root: Path, client: str, space: Path) -> dict:
    """Rebuild <space>/obs.db from capture/<client>/obs.db (the space is a cache).

    Refuses, without touching the destination, when the client capture does
    not exist or when the destination holds rows that did not come from this
    capture: a typo must never erase a populated space.
    """
    if not _CLIENT.fullmatch(client or ""):
        raise CommonsError("bad_field", f"bad client name {client!r}", field="client")
    cfg = C.load(Path(root))  # root must be a real Commons root, checked first
    if cfg.sink(client) != "commons":
        raise CommonsError("not_found",
                           f"client {client!r} is not registered with sink=commons "
                           f"in {root}; refusing to replace the space cache",
                           field="client")
    src = Path(root) / "capture" / client / "obs.db"
    if not src.is_file():
        raise CommonsError("not_found",
                           f"no capture for client {client!r} at {src}; refusing to "
                           "replace the space cache", field="client")
    src = capture_dir(root, client) / "obs.db"
    space = Path(space)
    dest = space / "obs.db"
    if dest.is_file() and not (space / BINDING).is_file():
        raise CommonsError("exists",
                           f"{dest} exists without a Commons binding mark; refusing "
                           "to replace a space this command did not create",
                           field="space")
    bound = _check_binding(space, Path(root), client)
    if dest.is_file() and not dest.is_symlink():
        from collections import Counter
        # The binding carries a watermark (synced_max_id / synced_max_ts):
        # rows at or below it were written by a previous sync of this client,
        # so capture pruning them later must not strand the space forever.
        # Rows above it still have to come from the capture. A legacy binding
        # without a watermark allows only the pruned prefix: rows older than
        # every row the capture still holds (prune evicts oldest first).
        watermark = bound.get("synced_max_id")
        watermark = watermark if isinstance(watermark, int) else None
        watermark_ts = bound.get("synced_max_ts")
        available = Counter(_full_rows(src))
        capture_min_ts = min((row[4] for row in available), default=None)
        foreign = 0
        for row in _full_rows_snapshot(dest):
            row_id, full = row[0], row[1:]
            if available[full] > 0:
                available[full] -= 1
                continue
            if watermark is not None and row_id <= watermark and (
                    not isinstance(watermark_ts, str) or full[4] <= watermark_ts):
                continue  # synced before, pruned from capture since
            if watermark is None and bound and (
                    capture_min_ts is None or full[4] < capture_min_ts):
                continue  # legacy mark: pruned prefix of a bound cache
            foreign += 1
        if foreign:
            raise CommonsError("exists",
                               f"{dest} holds {foreign} observation(s) "
                               f"that did not come from capture/{client}; refusing to "
                               "replace it", field="space")
    space.mkdir(parents=True, exist_ok=True)
    tmp = space / ".obs.db.cache-sync"
    for sfx in ("", "-wal", "-shm"):
        try:
            os.unlink(str(tmp) + sfx)
        except FileNotFoundError:
            pass
    dm = deepminer()
    conn = obsstore.connect(src)
    try:
        obsstore.prune(conn, max_age_days=dm.RETENTION_DAYS,
                       max_bytes=dm.RETENTION_BYTES)
    finally:
        conn.close()
    n = 0
    out = obsstore.connect(tmp)
    try:
        if src.exists():
            for r in _rows(src):
                obsstore._insert_observation(
                    out, tool=r["tool"], input_text=r["input"], output_text=r["output"],
                    project=r["project"], agent=r["agent"], session_id=r["session_id"],
                    ts=r["timestamp"], truncated=r["truncated"])
                n += 1
        out.commit()
        out.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        out.execute("PRAGMA journal_mode=DELETE")
    finally:
        out.close()
    conn = obsstore.connect(tmp)
    try:
        synced_max_id, synced_max_ts = conn.execute(
            "SELECT COALESCE(MAX(id), 0), COALESCE(MAX(ts), '') FROM observations").fetchone()
    finally:
        conn.close()
    if dest.is_file() and not dest.is_symlink():
        shutil.copyfile(dest, str(dest) + ".bak")
    os.replace(tmp, dest)
    # Sidecars belong to the replaced file; removing them before the replace
    # breaks live WAL connections and strands the space if the replace fails.
    for sfx in ("-wal", "-shm"):
        try:
            os.unlink(str(dest) + sfx)
        except FileNotFoundError:
            pass
    (space / BINDING).write_text(json.dumps(
        {"client": client, "root": str(Path(root).resolve()),
         "synced_max_id": int(synced_max_id), "synced_max_ts": synced_max_ts,
         "synced_rows": n}) + "\n")
    return {"client": client, "rows": n, "space": str(space)}


def dump(db_path: Path) -> list[tuple]:
    """Comparable content of an obs.db (for tests and the equality check)."""
    return [(r["tool"], r["input"], r["output"], r["project"], r["agent"], r["session_id"],
             r["timestamp"], r["truncated"]) for r in _rows(Path(db_path))]


def hook_main(argv: list[str]) -> int:
    """`python -m conscio_commons capture <event> --root R --client X [--space S]`.

    Fails open like the stock hook (a capture problem never blocks the agent), but
    writes the reason to stderr."""
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="commons capture")
    ap.add_argument("event", choices=list(EVENTS))
    ap.add_argument("--root", required=True)
    ap.add_argument("--client", required=True)
    ap.add_argument("--space")
    a = ap.parse_args(argv)
    raw = ""
    try:
        raw = sys.stdin.read() or "{}"
        payload = json.loads(raw)
        on_event(Path(a.root), a.client, a.event, payload, space=Path(a.space) if a.space else None)
    except Exception as e:                       # fail open, never silent
        msg = f"commons capture: {type(e).__name__}: {e}"
        print(msg, file=sys.stderr)
        try:  # a stderr line nobody reads is a dropped capture; keep a record
            log = Path(a.root) / "capture" / "hook-failures.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a", encoding="utf-8") as fh:
                fh.write(f"{a.client} {a.event}: {msg}\n")
            spool = log.parent / "failed"
            spool.mkdir(parents=True, exist_ok=True)
            import time as _time
            (spool / f"{int(_time.time() * 1000)}-{a.client}-{a.event}.json").write_text(
                json.dumps({"client": a.client, "event": a.event, "raw": raw,
                            "error": msg}, ensure_ascii=False))
        except OSError:
            pass
    return 0
