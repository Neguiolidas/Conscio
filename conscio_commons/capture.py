"""Single capture per client + local space as a cache. Spec §4 (+ R3).

The alternative hook REPLACES the deepminer PostToolUse/PostToolUseFailure entries
(hooks.example.json); it does not add to them. It reuses Conscio's own handler
(conscio_deepminer.on_tool + conscio.obsstore), so the record is byte-for-byte the
same shape the stock hook writes; only the destination changes:

  sink: local    -> <space>/obs.db                       (as today)
  sink: commons  -> <root>/capture/<client>/obs.db ONLY  (the space gets nothing)

R3: capture is a per-client SQLite append OUTSIDE the writer lock (SQLite
serializes concurrent appends); the single writer only serves wiki/.
`cache-sync` appends capture/<client> rows to <space>/obs.db: it only ever
adds rows, never replaces or deletes the space database. The watermark lives
inside the space database, in the same transaction as the rows it covers.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import uuid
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


BINDING = ".obs.db.commons-binding.json"
WATERMARK_TABLE = "commons_cache_sync"

# The watermark is a row inside the space database itself, written in the
# same transaction as the observations it covers: rows and mark commit or
# roll back together, so a crash can never advance one without the other.
# The binding file next to the database is only a mirror of it.
_WATERMARK_DDL = (
    "CREATE TABLE IF NOT EXISTS commons_cache_sync ("
    " id INTEGER PRIMARY KEY CHECK (id = 1),"
    " client TEXT NOT NULL,"
    " root TEXT NOT NULL,"
    " synced_max_capture_id INTEGER NOT NULL,"
    " synced_max_ts TEXT NOT NULL DEFAULT '',"
    " explicit_from_id INTEGER NOT NULL DEFAULT 1)")



def _ro_connect(path: Path) -> sqlite3.Connection:
    """Open an obs.db read-only: checking must never touch the file."""
    safe = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/._-~"
    quoted = "".join(chr(b) if b in safe else f"%{b:02X}"
                     for b in str(path).encode())
    conn = sqlite3.connect(f"file:{quoted}?mode=ro", uri=True)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}


def _capture_rows(src: Path) -> dict[int, tuple]:
    """Every capture row, id -> all stored columns except the id itself."""
    try:
        conn = _ro_connect(src)
        try:
            conn.execute("BEGIN")
            if not {"observations", "blobs", "obs_fts"} <= _tables(conn):
                raise CommonsError("io_error",
                                   f"capture {src} is not an obs.db; refusing "
                                   "to sync from it", field="client")
            rows = {r[0]: r[1:] for r in conn.execute(
                "SELECT id, tool, project, agent, session_id, ts, in_h, out_h, in_n, out_n, truncated FROM observations ORDER BY id")}
            conn.rollback()
            return rows
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise CommonsError("io_error", f"capture {src} unreadable: {e}",
                           field="client") from e


def _capture_payload(src: Path, ids: list[int]) -> dict[int, tuple]:
    """Blobs and FTS text for the capture rows about to be appended."""
    payload: dict[int, tuple] = {}
    try:
        conn = _ro_connect(src)
        try:
            conn.execute("BEGIN")
            for cid in ids:
                fts = conn.execute(
                    "SELECT tool, input, output FROM obs_fts WHERE rowid = ?",
                    (cid,)).fetchone()
                if fts is None:
                    raise CommonsError("io_error",
                                       f"capture row {cid} has no FTS entry; "
                                       "refusing to sync a partial row",
                                       field="client")
                hashes = conn.execute(
                    "SELECT in_h, out_h FROM observations WHERE id = ?",
                    (cid,)).fetchone()
                if hashes is None:
                    raise CommonsError("io_error",
                                       f"capture row {cid} vanished during "
                                       "sync; retry", field="client")
                blobs = []
                for h in hashes:
                    if h is None:
                        continue
                    blob = conn.execute(
                        "SELECT h, z, n FROM blobs WHERE h = ?", (h,)).fetchone()
                    if blob is None:
                        raise CommonsError("io_error",
                                           f"capture row {cid} references a "
                                           "missing blob; refusing to sync a "
                                           "partial row", field="client")
                    blobs.append(blob)
                payload[cid] = (fts, blobs)
            conn.rollback()
            return payload
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise CommonsError("io_error", f"capture {src} unreadable: {e}",
                           field="client") from e


def _watermark_of(conn: sqlite3.Connection, dest: Path) -> dict | None:
    if WATERMARK_TABLE not in _tables(conn):
        return None
    rows = conn.execute(
        "SELECT client, root, synced_max_capture_id, synced_max_ts,"
        " explicit_from_id FROM commons_cache_sync").fetchall()
    if len(rows) != 1:
        raise CommonsError("exists",
                           f"{dest} holds a malformed {WATERMARK_TABLE} mark "
                           f"({len(rows)} rows); refusing to touch it",
                           field="space")
    client, root, synced, synced_ts, explicit_from = rows[0]
    if (not isinstance(client, str) or not isinstance(root, str)
            or not isinstance(synced, int) or isinstance(synced, bool)
            or synced < 0 or not isinstance(synced_ts, str)
            or not isinstance(explicit_from, int)
            or isinstance(explicit_from, bool)
            or not 1 <= explicit_from <= synced + 1):
        raise CommonsError("exists",
                           f"{dest} holds a malformed {WATERMARK_TABLE} mark; "
                           "refusing to touch it", field="space")
    return {"client": client, "root": root, "synced_max_capture_id": synced,
            "synced_max_ts": synced_ts, "explicit_from_id": explicit_from}


def _space_state(conn: sqlite3.Connection, dest: Path) -> tuple[dict, dict | None]:
    tables = _tables(conn)
    if "observations" not in tables:
        if tables:
            raise CommonsError("exists",
                               f"{dest} is not an obs.db; refusing to touch it",
                               field="space")
        return {}, None
    rows = {r[0]: r[1:] for r in conn.execute(
        "SELECT id, tool, project, agent, session_id, ts, in_h, out_h, in_n, out_n, truncated FROM observations ORDER BY id")}
    return rows, _watermark_of(conn, dest)


def _space_state_snapshot(dest: Path) -> tuple[dict, dict | None]:
    """Read the destination via a copy so a refusal never touches it."""
    import tempfile
    try:
        with tempfile.TemporaryDirectory() as td:
            snap = Path(td) / "obs.db"
            shutil.copyfile(dest, snap)
            for sfx in ("-wal", "-shm"):
                side = Path(str(dest) + sfx)
                if side.is_file() and not side.is_symlink():
                    shutil.copyfile(side, str(snap) + sfx)
            conn = _ro_connect(snap)
            try:
                return _space_state(conn, dest)
            finally:
                conn.close()
    except sqlite3.Error as e:
        raise CommonsError("exists",
                           f"{dest} is unreadable ({e}); refusing to touch it",
                           field="space") from e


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
                           "to touch its cache", field="client")
    return bound


def _check_mirror(capture: dict[int, tuple], space_rows: dict[int, tuple],
                  watermark: dict, bound: dict, *, dest: Path,
                  capture_max: int) -> None:
    """Refuse a mark that diverges from its binding mirror.

    The mirror is written after the database commit, so it can lag the
    in-database mark only when a crash fell between the two writes. That
    lag is accepted only with proof the transaction really committed:
    every capture row the mark covers beyond the mirror is already in the
    space, and the space shows the append (a row past the mirror, more
    rows than the mirror counted, or the mark still present in the
    capture). An inflated mark has no such proof: the rows it claims to
    cover are in neither the space nor, after pruning, the capture, and
    accepting it would let those rows be pruned unsynced. A mirror ahead
    of the mark is never legitimate, because the mirror is written last
    and the mark only advances. A legacy binding without a mirror mark
    is treated as a mirror at zero, so a migration that crashed before
    rewriting it needs the same proof.
    """
    synced = watermark["synced_max_capture_id"]
    explicit_from = watermark["explicit_from_id"]
    bound_id = bound.get("synced_max_id")
    if bound_id is not None and (not isinstance(bound_id, int)
                                 or isinstance(bound_id, bool)
                                 or bound_id < 0):
        raise CommonsError(
            "exists",
            f"{dest} holds a malformed binding mirror mark "
            f"{bound_id!r}; refusing to touch it", field="space")
    if bound_id is not None and bound_id > synced:
        raise CommonsError(
            "exists",
            f"{dest} binding mirror mark {bound_id} is ahead of the "
            f"in-database mark {synced}; divergent mark, refusing to "
            "touch it", field="space")
    if bound_id == synced:
        return
    mirror = bound_id or 0
    from collections import Counter
    in_space = Counter(space_rows.values())
    uncovered = []
    for cid in sorted(capture):
        if not mirror < cid <= synced:
            continue
        if cid >= explicit_from:
            if space_rows.get(cid) != capture[cid]:
                uncovered.append(cid)
            elif in_space[capture[cid]] > 0:
                in_space[capture[cid]] -= 1
        elif in_space[capture[cid]] > 0:
            in_space[capture[cid]] -= 1
        else:
            uncovered.append(cid)
    bound_rows = bound.get("synced_rows")
    appended = (any(sid > mirror for sid in space_rows)
                or (isinstance(bound_rows, int)
                    and not isinstance(bound_rows, bool)
                    and len(space_rows) > bound_rows)
                or synced <= capture_max)
    if uncovered or not appended:
        raise CommonsError(
            "exists",
            f"{dest} in-database mark {synced} diverges from its binding "
            f"mirror mark {mirror} without the covered rows in the space; "
            "refusing to touch it", field="space")


def _plan(capture: dict[int, tuple], space_rows: dict[int, tuple],
          watermark: dict | None, bound: dict, *, client: str, root: Path,
          dest: Path, dest_exists: bool) -> tuple[list[tuple[int, int]], int, int, str]:
    """Decide the append, or refuse. Pure: no I/O, so the snapshot pre-check
    and the in-transaction re-check run the exact same rules.

    Returns (inserts, new_watermark, explicit_from_id, synced_max_ts) where
    inserts are (capture_id, space_id) pairs. Capture ids are preserved as
    space ids from explicit_from_id on; below it a legacy space may carry
    renumbered rows, which are matched by content instead of by id.
    """
    capture_max = max(capture, default=0)
    capture_max_ts = max((row[4] for row in capture.values()), default="")
    if watermark is not None:
        if (watermark["client"] != client
                or watermark["root"] != str(Path(root).resolve())):
            raise CommonsError(
                "exists",
                f"{dest} is marked for client {watermark['client']!r} of "
                f"{watermark['root']!r}, not {client!r} of {root}; refusing "
                "to touch its cache", field="client")
        synced = watermark["synced_max_capture_id"]
        explicit_from = watermark["explicit_from_id"]
        _check_mirror(capture, space_rows, watermark, bound, dest=dest,
                      capture_max=capture_max)
        foreign = [sid for sid in space_rows if sid > synced]
        if foreign:
            raise CommonsError(
                "exists",
                f"{dest} holds {len(foreign)} observation(s) above the sync "
                f"watermark that did not come from capture/{client}; "
                "refusing to touch it", field="space")
        tampered = [cid for cid in capture
                    if explicit_from <= cid <= synced
                    and cid in space_rows and space_rows[cid] != capture[cid]]
        if tampered:
            raise CommonsError(
                "exists",
                f"{dest} holds {len(tampered)} synced observation(s) whose "
                f"content no longer matches capture/{client}; refusing to "
                "touch it", field="space")
        inserts = [(cid, cid) for cid in sorted(capture)
                   if cid > synced
                   or (explicit_from <= cid <= synced and cid not in space_rows)]
        return (inserts, max(synced, capture_max), explicit_from,
                max(watermark["synced_max_ts"], capture_max_ts))
    if not dest_exists:
        return ([(cid, cid) for cid in sorted(capture)], capture_max, 1,
                capture_max_ts)
    # Legacy space: binding file only, written by the previous wholesale
    # sync. Match by full content; rows the capture has since pruned are
    # allowed only as the bound cache's own prefix, anything else is foreign.
    from collections import defaultdict
    by_content: dict[tuple, list[int]] = defaultdict(list)
    for cid in sorted(capture):
        by_content[capture[cid]].append(cid)
    bound_max = bound.get("synced_max_id")
    bound_max = bound_max if isinstance(bound_max, int) else None
    bound_max_ts = bound.get("synced_max_ts")
    capture_min_ts = min((row[4] for row in capture.values()), default=None)
    foreign = 0
    for sid in sorted(space_rows):
        full = space_rows[sid]
        if by_content[full]:
            by_content[full].pop(0)
            continue
        if bound_max is not None and sid <= bound_max and (
                not isinstance(bound_max_ts, str) or full[4] <= bound_max_ts):
            continue  # synced before, pruned from capture since
        if bound_max is None and bound and (
                capture_min_ts is None or full[4] < capture_min_ts):
            continue  # legacy mark: pruned prefix of a bound cache
        foreign += 1
    if foreign:
        raise CommonsError(
            "exists",
            f"{dest} holds {foreign} observation(s) that did not come from "
            f"capture/{client}; refusing to touch it", field="space")
    unmatched = sorted(cid for ids in by_content.values() for cid in ids)
    used = set(space_rows)
    inserts = []
    for cid in unmatched:
        target = cid
        if target in used:
            # A renumbered legacy row sits on this capture id. Park the row
            # on a free id at or below the capture maximum: capture ids are
            # never reused, so no future capture row can collide with it.
            target = next((i for i in range(1, capture_max + 1)
                           if i not in used), None)
            if target is None:
                raise CommonsError("io_error",
                                   f"no free id in {dest} for capture row "
                                   f"{cid}; refusing to renumber synced rows",
                                   field="space")
        used.add(target)
        inserts.append((cid, target))
    explicit_from = 1 if not space_rows else capture_max + 1
    # Seed the mark at least at the binding mark and the highest space
    # row: both were verified above as this cache's own, and a capture
    # that pruned its top row since the legacy copy must not strand the
    # space with a row above its own mark.
    seeded = max(capture_max, bound_max or 0, max(space_rows, default=0))
    seeded_ts = max(capture_max_ts,
                    bound_max_ts if isinstance(bound_max_ts, str) else "")
    return inserts, seeded, explicit_from, seeded_ts


def cache_sync(root: Path, client: str, space: Path) -> dict:
    """Append capture/<client> rows to <space>/obs.db. Append only: the
    space database is never replaced or deleted, and rows already synced
    stay even after the capture prunes them.

    Refuses, without touching the destination, when the root is not a real
    Commons root, the client is not registered with sink=commons, the
    capture does not exist, the destination has no binding mark or a
    divergent mark, or it holds rows that did not come from this capture:
    a typo must never erase a populated space.
    """
    if not _CLIENT.fullmatch(client or ""):
        raise CommonsError("bad_field", f"bad client name {client!r}", field="client")
    root = Path(root)
    cfg = C.load(root)  # root must be a real Commons root, checked first
    if cfg.sink(client) != "commons":
        raise CommonsError("not_found",
                           f"client {client!r} is not registered with sink=commons "
                           f"in {root}; refusing to touch the space cache",
                           field="client")
    src = root / "capture" / client / "obs.db"
    if not src.is_file():
        raise CommonsError("not_found",
                           f"no capture for client {client!r} at {src}; refusing to "
                           "touch the space cache", field="client")
    src = capture_dir(root, client) / "obs.db"  # symlink checks, creates nothing new
    space = Path(space)
    dest = space / "obs.db"
    if space.exists() and not space.is_dir():
        raise CommonsError("exists", f"{space} is not a directory", field="space")
    if dest.is_symlink() or (space / BINDING).is_symlink():
        raise CommonsError("symlink_refused",
                           f"{dest} or its binding mark is a symlink; refusing "
                           "to write through it", field="space")
    if dest.exists() and not dest.is_file():
        raise CommonsError("exists", f"{dest} is not a regular file",
                           field="space")
    dest_exists = dest.is_file()
    if dest_exists and not (space / BINDING).is_file():
        raise CommonsError("exists",
                           f"{dest} exists without a Commons binding mark; refusing "
                           "to touch a space this command did not create",
                           field="space")
    bound = _check_binding(space, root, client)
    capture = _capture_rows(src)
    if dest_exists:
        space_rows, watermark = _space_state_snapshot(dest)
        _plan(capture, space_rows, watermark, bound, client=client, root=root,
              dest=dest, dest_exists=True)  # pre-check: refusal touches nothing
    space.mkdir(parents=True, exist_ok=True)
    if not dest_exists:
        # Orphan sidecars of a deleted cache would corrupt the fresh file.
        for sfx in ("-wal", "-shm"):
            try:
                os.unlink(str(dest) + sfx)
            except FileNotFoundError:
                pass
        if not bound:
            # Binding first: a crash after this leaves a bound empty space
            # the next sync can fill, never an unbound populated one.
            (space / BINDING).write_text(json.dumps(
                {"client": client, "root": str(root.resolve()),
                 "synced_max_id": 0, "synced_max_ts": "", "synced_rows": 0}) + "\n")
    conn = obsstore.connect(dest)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            space_rows, watermark = _space_state(conn, dest)
            inserts, new_watermark, explicit_from, synced_max_ts = _plan(
                capture, space_rows, watermark, bound, client=client, root=root,
                dest=dest, dest_exists=dest_exists)
            payload = _capture_payload(src, [cid for cid, _ in inserts])
            conn.execute(_WATERMARK_DDL)
            for cid, target in inserts:
                fts, blobs = payload[cid]
                for blob in blobs:
                    conn.execute("INSERT OR IGNORE INTO blobs(h, z, n)"
                                 " VALUES(?, ?, ?)", blob)
                conn.execute(
                    "INSERT INTO observations(id, tool, project, agent, session_id, ts, in_h, out_h, in_n, out_n, truncated)"
                    " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (target, *capture[cid]))
                conn.execute(
                    "INSERT INTO obs_fts(rowid, tool, input, output)"
                    " VALUES(?, ?, ?, ?)", (target, *fts))
            conn.execute(
                "INSERT INTO commons_cache_sync"
                "(id, client, root, synced_max_capture_id, synced_max_ts,"
                " explicit_from_id) VALUES(1, ?, ?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET"
                " client = excluded.client, root = excluded.root,"
                " synced_max_capture_id = excluded.synced_max_capture_id,"
                " synced_max_ts = excluded.synced_max_ts,"
                " explicit_from_id = excluded.explicit_from_id",
                (client, str(root.resolve()), new_watermark, synced_max_ts,
                 explicit_from))
            total = conn.execute(
                "SELECT COUNT(*) FROM observations").fetchone()[0]
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    except sqlite3.Error as e:
        raise CommonsError("io_error",
                           f"cache-sync into {dest} failed and rolled back: {e}",
                           field="space") from e
    finally:
        conn.close()
    # Mirror only: the in-database watermark above is authoritative, so a
    # stale binding after a crash here cannot strand or corrupt the space.
    (space / BINDING).write_text(json.dumps(
        {"client": client, "root": str(root.resolve()),
         "synced_max_id": int(new_watermark), "synced_max_ts": synced_max_ts,
         "synced_rows": int(total)}) + "\n")
    return {"client": client, "rows": int(total), "added": len(inserts),
            "synced_max_id": int(new_watermark), "space": str(space)}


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
            _spool_failure(Path(a.root), a.client, a.event, a.space, raw, msg)
        except OSError:
            pass  # stderr above is the last resort; never block the agent
    return 0


def _spool_failure(root: Path, client: str, event: str, space: str | None,
                   raw: str, msg: str) -> None:
    """Durable record of a failed capture, replayable from capture/failed/.

    One file per failure under a random name (the client string never
    reaches the path), written to a temp file, fsynced, then renamed into
    place so a crash cannot leave a torn payload behind."""
    capture = root / "capture"
    spool = capture / "failed"
    for d in (capture, spool):
        if d.is_symlink():
            raise OSError(f"{d} is a symlink")
    spool.mkdir(parents=True, exist_ok=True)
    for d in (capture, spool):
        st = os.lstat(d)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise OSError(f"{d} is not a plain directory")
    log = capture / "hook-failures.log"
    if not log.is_symlink():
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{client} {event}: {msg}\n")
    name = f"{uuid.uuid4().hex}.json"
    tmp = spool / (name + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps({"root": str(root), "client": client,
                             "event": event, "space": space, "raw": raw,
                             "error": msg}, ensure_ascii=False))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, spool / name)
    dfd = os.open(spool, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
