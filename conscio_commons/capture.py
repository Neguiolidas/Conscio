"""Capture into the normal space. Spec §4 (+ R3).

The alternative hook REPLACES the deepminer PostToolUse/PostToolUseFailure entries
(hooks.example.json); it does not add to them. It reuses Conscio's own handler
(conscio_deepminer._HANDLERS + conscio.obsstore), so the record is byte-for-byte the
same shape the stock hook writes into <space>/obs.db.

R3: capture is a SQLite append OUTSIDE the writer lock (SQLite serializes concurrent
appends); the single writer only serves wiki/.
"""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import sys
from pathlib import Path

from conscio import obsstore

from . import config as C
from .errors import CommonsError

_DEEPMINER = None
EVENTS = ("post-tool-use", "post-tool-use-failure", "pre-compact", "post-compact")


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


def record(event: str, payload: dict, space: Path | None) -> None:
    """Write one deepminer event (tool call or compaction) into the space's obs.db."""
    if event not in EVENTS:
        raise CommonsError("bad_field", f"unknown event {event!r}", field="event")
    if space is None:
        raise CommonsError("bad_field", "capture needs --space", field="space")
    Path(space).mkdir(parents=True, exist_ok=True)
    deepminer()._HANDLERS[event](payload, obsstore, Path(space))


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
    """`python -m conscio_commons capture <event> --root R --client X --space S`.

    Fails open like the stock hook (a capture problem never blocks the agent), but
    writes the reason to stderr and to capture/hook-failures.log. The failed
    payload itself is not stored."""
    import argparse
    ap = argparse.ArgumentParser(prog="commons capture")
    ap.add_argument("event", choices=list(EVENTS))
    ap.add_argument("--root", required=True)
    ap.add_argument("--client", required=True)
    ap.add_argument("--space")
    a = ap.parse_args(argv)
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        space = None if a.space is None or C.is_blank(a.space) else Path(a.space)  # blank counts as missing
        record(a.event, payload, space)
    except Exception as e:                       # fail open, never silent
        msg = f"commons capture: {type(e).__name__}: {e}"
        print(msg, file=sys.stderr)
        if C.is_blank(a.root):  # Path("") is "."; with no root, never write a log into the cwd
            print("commons capture: no failure log written: --root is empty or not set", file=sys.stderr)
        else:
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
