"""v4.13.0 review fixes: cache-sync is append-only and must never
erase, replace or strand a populated space."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conscio import obsstore
from conscio_commons import capture as CAP
from conscio_commons import page as P
from conscio_commons.errors import CommonsError

HERE = Path(__file__).resolve().parents[2]


def _seed(db: Path, tool: str, n: int = 3) -> None:
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.parent.parent.name == "capture":
        from conscio_commons import config as C
        root = db.parents[2]
        if (root / "commons.yaml").exists():
            cfg = C.load(root)
            cfg.clients[db.parent.name] = {"sink": "commons"}
            C.save(root, cfg)
    conn = obsstore.connect(db)
    try:
        for i in range(n):
            obsstore._insert_observation(
                conn, tool=tool, input_text=f"in{i}", output_text=f"out{i}",
                project="p", agent="a", session_id="s", ts="2026-12-30T00:00:00Z",
                truncated=False)
        conn.commit()
    finally:
        conn.close()


def _cli_cache_sync(root, client, space):
    return subprocess.run(
        [sys.executable, "-m", "conscio_commons", "--root", str(root),
         "cache-sync", "--client", client, "--space", str(space)],
        capture_output=True, text=True, cwd=str(HERE))


def test_cache_sync_unknown_client_refuses_and_keeps_space(root, tmp_path):
    space = tmp_path / "space"
    _seed(space / "obs.db", "Bash")
    before = (space / "obs.db").read_bytes()
    r = _cli_cache_sync(root, "typo-client", space)
    assert r.returncode != 0, r.stdout
    assert (space / "obs.db").read_bytes() == before
    assert len(CAP.dump(space / "obs.db")) == 3


def test_cache_sync_foreign_rows_refuse_and_keep_space(root, tmp_path):
    _seed(root / "capture" / "beta-a" / "obs.db", "Read")
    space = tmp_path / "space"
    _seed(space / "obs.db", "Bash")
    before = (space / "obs.db").read_bytes()
    r = _cli_cache_sync(root, "beta-a", space)
    assert r.returncode != 0, r.stdout
    assert (space / "obs.db").read_bytes() == before
    assert [row[0] for row in CAP.dump(space / "obs.db")] == ["Bash"] * 3


def test_cache_sync_same_client_resync_still_works(root, tmp_path):
    _seed(root / "capture" / "beta-a" / "obs.db", "Read")
    space = tmp_path / "space"
    r = _cli_cache_sync(root, "beta-a", space)
    assert r.returncode == 0, r.stdout
    assert CAP.dump(space / "obs.db") == CAP.dump(root / "capture" / "beta-a" / "obs.db")
    r = _cli_cache_sync(root, "beta-a", space)  # re-sync over own cache
    assert r.returncode == 0, r.stdout
    assert len(CAP.dump(space / "obs.db")) == 3


def test_trailing_newline_rejected_everywhere():
    with pytest.raises(CommonsError):
        P.check_id("decisions/x\n")
    assert P.PAGE_ID_RE.fullmatch("decisions/x")
    assert not P.PAGE_ID_RE.fullmatch("decisions/x\n")
    for rx, good in ((P.SHA_RE, "a" * 64), (P.KEY_RE, "ed25519:" + "a" * 64),
                     (P.TAG_RE, "tag"), (P.GIT_REF_RE, "git:repo@abc1234"),
                     (P.AGENT_RE, "agent:" + "a" * 8 + "-" + "b" * 4 + "-" + "c" * 4
                      + "-" + "d" * 4 + "-" + "e" * 12),
                     (P.TS_RE, "2026-12-30T00:00:00.000000Z")):
        assert rx.fullmatch(good), rx.pattern
        assert not rx.fullmatch(good + "\n"), rx.pattern
    from conscio_commons import config as C
    assert C._NAME.fullmatch("client-1")
    assert not C._NAME.fullmatch("client-1\n")


def test_cli_refuses_non_linux(monkeypatch, capsys):
    from conscio_commons import cli
    monkeypatch.setattr(sys, "platform", "win32")
    rc = cli.main(["--root", "/nonexistent", "status"])
    out = capsys.readouterr().out
    assert rc != 0
    assert "Linux" in out


def test_cache_sync_binding_and_no_replace(root, tmp_path):
    _seed(root / "capture" / "beta-a" / "obs.db", "Read")
    _seed(root / "capture" / "beta-b" / "obs.db", "Read")  # same rows, other client
    space = tmp_path / "space"
    assert _cli_cache_sync(root, "beta-a", space).returncode == 0
    assert (space / CAP.BINDING).is_file()
    inode = (space / "obs.db").stat().st_ino
    r = _cli_cache_sync(root, "beta-b", space)  # binding mismatch refuses
    assert r.returncode != 0, r.stdout
    assert _cli_cache_sync(root, "beta-a", space).returncode == 0
    assert (space / "obs.db").stat().st_ino == inode  # appended, never replaced
    assert not (space / "obs.db.bak").exists()  # no replacement, no backup


def test_cache_sync_full_field_foreign(root, tmp_path):
    _seed(root / "capture" / "beta-a" / "obs.db", "Read")
    space = tmp_path / "space"
    assert _cli_cache_sync(root, "beta-a", space).returncode == 0
    import sqlite3
    c = sqlite3.connect(space / "obs.db")
    c.execute("UPDATE observations SET in_n = in_n + 999 WHERE id = 1")
    c.commit(); c.close()
    (space / CAP.BINDING).unlink()  # isolate the row check from the binding
    r = _cli_cache_sync(root, "beta-a", space)
    assert r.returncode != 0, r.stdout


def test_cache_sync_refusal_keeps_sidecars(root, tmp_path):
    """A refused sync touches nothing, sidecars included: the destination
    is judged from a snapshot copy, never opened in place."""
    _seed(root / "capture" / "beta-a" / "obs.db", "Read")
    space = tmp_path / "space"
    _seed(space / "obs.db", "Bash")  # foreign rows
    (space / CAP.BINDING).write_text(json.dumps(
        {"client": "beta-a", "root": str(root.resolve())}))
    (space / "obs.db-wal").write_bytes(b"wal")
    (space / "obs.db-shm").write_bytes(b"shm")
    with pytest.raises(CommonsError):
        CAP.cache_sync(root, "beta-a", space)
    assert (space / "obs.db-wal").read_bytes() == b"wal"
    assert (space / "obs.db-shm").read_bytes() == b"shm"


def test_hook_failure_leaves_durable_record(root, tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    rc = CAP.hook_main(["post-tool-use", "--root", str(root), "--client", "beta-a"])
    assert rc == 0  # fail open, never blocks the agent
    log = root / "capture" / "hook-failures.log"
    assert log.is_file() and "beta-a" in log.read_text()


def test_cache_sync_unbound_populated_space_refuses(root, tmp_path):
    _seed(root / "capture" / "beta-a" / "obs.db", "Read")
    space = tmp_path / "space"
    _seed(space / "obs.db", "Read")  # identical rows, but no binding mark
    r = _cli_cache_sync(root, "beta-a", space)
    assert r.returncode != 0, r.stdout


def test_cache_sync_invalid_root_refuses(tmp_path):
    fake = tmp_path / "fake"
    _seed(fake / "capture" / "invented" / "obs.db", "Read")
    space = tmp_path / "space"
    _seed(space / "obs.db", "Bash", n=5)
    r = _cli_cache_sync(fake, "invented", space)
    assert r.returncode != 0, r.stdout
    assert len(CAP.dump(space / "obs.db")) == 5
    assert not (fake / "capture" / "typo").exists()


def test_capture_pruned_on_session_start(root, tmp_path):
    from conscio_commons import config as C
    cfg = C.load(root); cfg.clients["beta-a"] = {"sink": "commons"}; C.save(root, cfg)
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    import sqlite3
    c = sqlite3.connect(cap)
    c.execute("UPDATE observations SET ts = '2020-01-01T00:00:00' WHERE id = 1")
    c.commit(); c.close()
    CAP.on_event(root, "beta-a", "session-start", {"session_id": "s2"})
    assert len(CAP.dump(cap)) == 2


def test_hook_failure_spools_payload(root, monkeypatch):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"tool_name": "Bash"}'))
    def boom(*a, **k):
        raise RuntimeError("sink down")
    monkeypatch.setattr(CAP, "on_event", boom)
    rc = CAP.hook_main(["post-tool-use", "--root", str(root), "--client", "beta-a"])
    assert rc == 0
    spooled = list((root / "capture" / "failed").glob("*.json"))
    assert len(spooled) == 1
    assert "Bash" in spooled[0].read_text()


def _set_ts(db, row_id, ts):
    import sqlite3
    c = sqlite3.connect(db)
    c.execute("UPDATE observations SET ts = ? WHERE id = ?", (ts, row_id))
    c.commit(); c.close()


def test_cache_sync_after_capture_prune_still_syncs(root, tmp_path):
    """Pruning the capture must not strand the space: rows already synced and
    later pruned from capture are not foreign, so the next sync still runs."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    assert _cli_cache_sync(root, "beta-a", space).returncode == 0
    assert len(CAP.dump(space / "obs.db")) == 3
    _set_ts(cap, 1, "2020-01-01T00:00:00")  # row ages out after being synced
    CAP.on_event(root, "beta-a", "session-start", {"session_id": "s2"})
    assert len(CAP.dump(cap)) == 2  # capture pruned the old row
    r = _cli_cache_sync(root, "beta-a", space)
    assert r.returncode == 0, r.stdout
    # append-only: the pruned row stays in the space, the watermark holds
    assert len(CAP.dump(space / "obs.db")) == 3
    assert len(CAP.dump(cap)) == 2
    bound = json.loads((space / CAP.BINDING).read_text())
    assert bound["synced_max_id"] == 3
    assert bound["synced_max_ts"] == "2026-12-30T00:00:00Z"


def test_cache_sync_foreign_after_prune_still_refuses(root, tmp_path):
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    assert _cli_cache_sync(root, "beta-a", space).returncode == 0
    _set_ts(cap, 1, "2020-01-01T00:00:00")
    CAP.on_event(root, "beta-a", "session-start", {"session_id": "s2"})
    _seed(space / "obs.db", "Bash", n=1)  # foreign row after the sync
    before = CAP.dump(space / "obs.db")
    r = _cli_cache_sync(root, "beta-a", space)
    assert r.returncode != 0, r.stdout
    assert CAP.dump(space / "obs.db") == before


def test_cache_sync_legacy_binding_without_watermark_unsticks(root, tmp_path):
    """A binding written before the watermark existed must not strand a space
    whose oldest rows were pruned from the capture."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    assert _cli_cache_sync(root, "beta-a", space).returncode == 0
    _set_ts(cap, 1, "2020-01-01T00:00:00")
    _set_ts(space / "obs.db", 1, "2020-01-01T00:00:00")
    bound = json.loads((space / CAP.BINDING).read_text())
    for k in list(bound):
        if k.startswith("synced_"):
            del bound[k]
    (space / CAP.BINDING).write_text(json.dumps(bound))
    CAP.on_event(root, "beta-a", "session-start", {"session_id": "s2"})
    assert len(CAP.dump(cap)) == 2
    r = _cli_cache_sync(root, "beta-a", space)
    assert r.returncode == 0, r.stdout
    assert len(CAP.dump(space / "obs.db")) == 3  # nothing erased, ever
    r = _cli_cache_sync(root, "beta-a", space)  # and it stays unstuck
    assert r.returncode == 0, r.stdout
    assert len(CAP.dump(space / "obs.db")) == 3
