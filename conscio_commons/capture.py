"""Single capture per client. Spec §4 (+ R3).

The alternative hook REPLACES the deepminer PostToolUse/PostToolUseFailure entries
(hooks.example.json); it does not add to them. It reuses Conscio's own handler
(conscio_deepminer.on_tool + conscio.obsstore), so the record is byte-for-byte the
same shape the stock hook writes; only the destination changes:

  sink: local    -> <space>/obs.db                       (as today)
  sink: commons  -> <root>/capture/<client>/obs.db ONLY  (the space gets nothing)

R3: capture is a per-client SQLite append OUTSIDE the writer lock (SQLite
serializes concurrent appends); the single writer only serves wiki/.
This version ships no command that copies capture rows into a space:
with sink=commons the rows stay in capture/<client>/obs.db, pruned on
session start by the same age and size retention as the stock hook.
"""
from __future__ import annotations

import importlib.util
import os
import re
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
    """Route every deepminer event that WRITES obs.db (tool calls and both
    compaction events) to the client's single sink, so compaction records
    land with the tool calls they belong to."""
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


def dump(db_path: Path) -> list[tuple]:
    """Comparable content of an obs.db (for tests and the equality check)."""
    return [(r["tool"], r["input"], r["output"], r["project"], r["agent"], r["session_id"],
             r["timestamp"], r["truncated"]) for r in _rows(Path(db_path))]


def hook_main(argv: list[str]) -> int:
    """`python -m conscio_commons capture <event> --root R --client X [--space S]`.

    Fails open like the stock hook (a capture problem never blocks the agent), but
    writes the reason to stderr and to capture/hook-failures.log. The failed
    payload itself is not stored."""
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
            _log_failure(Path(a.root), a.client, a.event, msg)
        except OSError:
            pass  # stderr above is the last resort; never block the agent
    return 0


def _log_failure(root: Path, client: str, event: str, msg: str) -> None:
    """One line per failed capture in capture/hook-failures.log."""
    capture = root / "capture"
    if capture.is_symlink():
        raise OSError(f"{capture} is a symlink")
    capture.mkdir(parents=True, exist_ok=True)
    st = os.lstat(capture)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise OSError(f"{capture} is not a plain directory")
    log = capture / "hook-failures.log"
    if not log.is_symlink():
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{client} {event}: {msg}\n")
