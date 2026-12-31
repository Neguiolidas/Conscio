"""Append-only cache-sync: the space obs.db is only ever added to.

The watermark lives inside the space database (commons_cache_sync table),
written in the same transaction as the rows it covers. The binding file is
a mirror, never the only copy.
"""
import io
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from conscio import obsstore
from conscio_commons import capture as CAP
from conscio_commons.errors import CommonsError

HERE = Path(__file__).resolve().parents[2]


def _seed(db: Path, tool: str, n: int = 3, start: int = 0) -> None:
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
        for i in range(start, start + n):
            obsstore._insert_observation(
                conn, tool=tool, input_text=f"in{i}", output_text=f"out{i}",
                project="p", agent="a", session_id="s",
                ts="2026-12-30T00:00:00Z", truncated=False)
        conn.commit()
    finally:
        conn.close()


def _ids(db: Path) -> list[int]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return [r[0] for r in conn.execute("SELECT id FROM observations ORDER BY id")]
    finally:
        conn.close()


def _watermark(db: Path) -> dict:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert "commons_cache_sync" in tables, tables
        row = conn.execute(
            "SELECT client, root, synced_max_capture_id FROM commons_cache_sync").fetchall()
        assert len(row) == 1, row
        return {"client": row[0][0], "root": row[0][1], "synced_max_capture_id": row[0][2]}
    finally:
        conn.close()


def _cli(root, client, space):
    return subprocess.run(
        [sys.executable, "-m", "conscio_commons", "--root", str(root),
         "cache-sync", "--client", client, "--space", str(space)],
        capture_output=True, text=True, cwd=str(HERE))


def test_restart_resync_idempotent_and_never_replaces(root, tmp_path):
    """Sync, close everything (separate CLI processes), sync again: same
    rows, same ids, same file (append only, never replaced)."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    assert _cli(root, "beta-a", space).returncode == 0
    dest = space / "obs.db"
    inode = dest.stat().st_ino
    assert _ids(dest) == [1, 2, 3]
    wm = _watermark(dest)
    assert wm is not None and wm["client"] == "beta-a"
    assert wm["root"] == str(root.resolve())
    assert wm["synced_max_capture_id"] == 3
    # binding file mirrors the in-database watermark
    bound = json.loads((space / CAP.BINDING).read_text())
    assert bound["synced_max_id"] == 3
    # reopen in a fresh process and sync again: idempotent, no duplicates
    r = _cli(root, "beta-a", space)
    assert r.returncode == 0, r.stdout
    assert _ids(dest) == [1, 2, 3]
    assert CAP.dump(dest) == CAP.dump(cap)
    assert dest.stat().st_ino == inode  # appended to, never replaced
    assert not (space / "obs.db.bak").exists()


def test_ids_preserved_across_gaps_and_capture_prune(root, tmp_path):
    """Capture ids are preserved in the space, the watermark only advances,
    and pruning already-synced capture rows never strands the next sync."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read", n=5)
    conn = sqlite3.connect(cap)
    conn.execute("DELETE FROM observations WHERE id IN (2, 4)")
    conn.execute("DELETE FROM obs_fts WHERE rowid IN (2, 4)")
    conn.commit(); conn.close()
    space = tmp_path / "space"
    assert _cli(root, "beta-a", space).returncode == 0
    dest = space / "obs.db"
    assert _ids(dest) == [1, 3, 5]  # gaps preserved, never renumbered
    assert _watermark(dest)["synced_max_capture_id"] == 5
    _seed(cap, "Bash", n=2, start=5)  # capture ids 6, 7
    # prune already-synced rows from the capture between syncs
    conn = sqlite3.connect(cap)
    conn.execute("UPDATE observations SET ts='2020-01-01T00:00:00' WHERE id IN (1, 3)")
    conn.commit(); conn.close()
    CAP.on_event(root, "beta-a", "session-start", {"session_id": "s2"})
    assert _ids(cap) == [5, 6, 7]
    r = _cli(root, "beta-a", space)
    assert r.returncode == 0, r.stdout
    assert _ids(dest) == [1, 3, 5, 6, 7]  # pruned rows stay, new rows appended
    assert _watermark(dest)["synced_max_capture_id"] == 7
    assert _cli(root, "beta-a", space).returncode == 0
    assert _ids(dest) == [1, 3, 5, 6, 7]


def test_mid_transaction_failure_rolls_back_rows_and_watermark(root, tmp_path):
    """A failure injected mid-transaction leaves the space intact: no
    partial rows, no advanced watermark, and the next sync completes."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    _seed(cap, "Bash", n=2, start=3)  # capture ids 4, 5
    conn = sqlite3.connect(dest)
    conn.execute(
        "CREATE TRIGGER injected_failure BEFORE INSERT ON observations"
        " WHEN NEW.id = 5 BEGIN SELECT RAISE(ABORT, 'injected'); END")
    conn.commit(); conn.close()
    with pytest.raises(CommonsError):
        CAP.cache_sync(root, "beta-a", space)
    assert _ids(dest) == [1, 2, 3]  # row 4 rolled back with row 5
    assert _watermark(dest)["synced_max_capture_id"] == 3
    conn = sqlite3.connect(dest)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        conn.execute("DROP TRIGGER injected_failure")
        conn.commit()
    finally:
        conn.close()
    CAP.cache_sync(root, "beta-a", space)
    assert _ids(dest) == [1, 2, 3, 4, 5]
    assert _watermark(dest)["synced_max_capture_id"] == 5


def test_watermark_table_divergence_refuses(root, tmp_path):
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    conn = sqlite3.connect(dest)
    conn.execute("UPDATE commons_cache_sync SET client='someone-else'")
    conn.commit(); conn.close()
    before = CAP.dump(dest)
    with pytest.raises(CommonsError):
        CAP.cache_sync(root, "beta-a", space)
    assert CAP.dump(dest) == before


def test_tampered_synced_row_refuses(root, tmp_path):
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    conn = sqlite3.connect(dest)
    conn.execute("UPDATE observations SET in_n = in_n + 999 WHERE id = 1")
    conn.commit(); conn.close()
    with pytest.raises(CommonsError):
        CAP.cache_sync(root, "beta-a", space)


def test_legacy_binding_space_migrates_to_in_db_watermark(root, tmp_path):
    """A space written by the previous wholesale-replace sync (binding file
    only, no watermark table) migrates instead of being stranded."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    _seed(space / "obs.db", "Read")  # same rows, legacy renumbered copy
    (space / CAP.BINDING).write_text(json.dumps(
        {"client": "beta-a", "root": str(root.resolve())}))
    inode = (space / "obs.db").stat().st_ino
    _seed(cap, "Bash", n=1, start=3)  # capture id 4 is new
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    assert _ids(dest) == [1, 2, 3, 4]
    assert _watermark(dest)["synced_max_capture_id"] == 4
    assert dest.stat().st_ino == inode
    CAP.cache_sync(root, "beta-a", space)  # idempotent after migration
    assert _ids(dest) == [1, 2, 3, 4]


def test_registered_client_without_capture_creates_no_folder(root, tmp_path):
    from conscio_commons import config as C
    cfg = C.load(root)
    cfg.clients["ghost"] = {"sink": "commons"}
    C.save(root, cfg)
    space = tmp_path / "space"
    _seed(space / "obs.db", "Bash")
    before = (space / "obs.db").read_bytes()
    r = _cli(root, "ghost", space)
    assert r.returncode != 0, r.stdout
    assert not (root / "capture" / "ghost").exists()
    assert (space / "obs.db").read_bytes() == before


def test_dest_symlink_refuses_and_keeps_target(root, tmp_path):
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    space.mkdir()
    target = tmp_path / "target.db"
    _seed(target, "Bash")
    before = target.read_bytes()
    (space / "obs.db").symlink_to(target)
    (space / CAP.BINDING).write_text(json.dumps(
        {"client": "beta-a", "root": str(root.resolve())}))
    with pytest.raises(CommonsError):
        CAP.cache_sync(root, "beta-a", space)
    assert target.read_bytes() == before


def test_hook_failure_spool_is_replayable_and_contained(root, tmp_path, monkeypatch):
    """Failed hook payloads land in capture/failed with everything needed
    to replay, one file per failure, never escaping the spool folder."""
    def boom(*a, **k):
        raise RuntimeError("sink down")
    monkeypatch.setattr(CAP, "on_event", boom)
    space = tmp_path / "space"
    for payload in ('{"tool_name": "Bash"}', '{"tool_name": "Read"}'):
        monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
        rc = CAP.hook_main(["post-tool-use", "--root", str(root),
                            "--client", "../../evil", "--space", str(space)])
        assert rc == 0
    spooled = sorted((root / "capture" / "failed").glob("*.json"))
    assert len(spooled) == 2  # no overwrite between failures
    records = [json.loads(p.read_text()) for p in spooled]
    assert {r["raw"] for r in records} == {'{"tool_name": "Bash"}', '{"tool_name": "Read"}'}
    assert all(r["space"] == str(space) for r in records)
    assert all(r["event"] == "post-tool-use" for r in records)
    assert not (tmp_path / "evil").exists()


def test_cli_import_does_not_load_fsafe_and_refuses_non_linux():
    """The console entry point imports conscio_commons.cli: importing it
    must not pull fsafe (POSIX-only) before the platform refusal."""
    code = (
        "import sys\n"
        "from conscio_commons import cli\n"
        "assert 'conscio_commons.fsafe' not in sys.modules, 'fsafe loaded at import'\n"
        "sys.platform = 'win32'\n"
        "rc = cli.main(['--root', '/nonexistent', 'status'])\n"
        "assert rc != 0\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, cwd=str(HERE))
    assert r.returncode == 0, r.stderr
    assert "Linux" in r.stdout


def test_perf_test_outside_blocking_gates():
    """The search perf test must not block CI or release; the other
    Commons tests stay in both gates."""
    for name in ("ci.yml", "release.yml"):
        text = (HERE / ".github" / "workflows" / name).read_text()
        assert "tests/commons/test_*.py" in text, name
        assert "test_perf.py" in text and "continue" in text, name
    ci = (HERE / ".github" / "workflows" / "ci.yml").read_text()
    assert "continue-on-error: true" in ci  # perf runs, never blocks


def test_inflated_watermark_divergent_from_binding_refuses_untouched(root, tmp_path):
    """In-database mark inflated past the binding mirror (999 against a
    mirror saying 10) is a divergent mark: refuse without touching the
    destination database or the binding, even with a new capture row."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read", n=10)
    space = tmp_path / "space"
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    assert json.loads((space / CAP.BINDING).read_text())["synced_max_id"] == 10
    conn = sqlite3.connect(dest)
    conn.execute("UPDATE commons_cache_sync SET synced_max_capture_id = 999")
    conn.commit(); conn.close()
    _seed(cap, "Bash", n=1, start=10)  # capture id 11 is new
    dest_before = dest.read_bytes()
    binding_before = (space / CAP.BINDING).read_bytes()
    with pytest.raises(CommonsError):
        CAP.cache_sync(root, "beta-a", space)
    assert dest.read_bytes() == dest_before
    assert (space / CAP.BINDING).read_bytes() == binding_before
    assert _ids(dest) == list(range(1, 11))  # row 11 did not slip in
    assert _watermark(dest)["synced_max_capture_id"] == 999


def test_binding_behind_watermark_after_crash_accepted(root, tmp_path):
    """Binding mirror behind the in-database mark is legitimate only as a
    crash between the database commit and the mirror write: the space
    already holds the rows the mark covers, so the next sync proceeds
    even after the capture prunes those rows."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    stale_binding = (space / CAP.BINDING).read_bytes()  # mirror says 3
    _seed(cap, "Bash", n=2, start=3)  # capture ids 4, 5
    CAP.cache_sync(root, "beta-a", space)
    assert _watermark(dest)["synced_max_capture_id"] == 5
    (space / CAP.BINDING).write_bytes(stale_binding)  # crash before mirror
    conn = sqlite3.connect(cap)  # capture prunes the covered rows
    conn.execute("DELETE FROM observations WHERE id IN (4, 5)")
    conn.execute("DELETE FROM obs_fts WHERE rowid IN (4, 5)")
    conn.commit(); conn.close()
    _seed(cap, "Bash", n=1, start=5)  # capture id 6 is new
    result = CAP.cache_sync(root, "beta-a", space)
    assert result["added"] == 1
    assert _ids(dest) == [1, 2, 3, 4, 5, 6]
    assert _watermark(dest)["synced_max_capture_id"] == 6
    assert json.loads((space / CAP.BINDING).read_text())["synced_max_id"] == 6


def test_legacy_binding_ahead_of_pruned_capture_migrates(root, tmp_path):
    """A legacy space whose binding mark is ahead of the capture maximum
    because the capture pruned its top row migrates with the mark seeded
    from the binding, instead of stranding on the pruned space row."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read", n=5)
    space = tmp_path / "space"
    _seed(space / "obs.db", "Read", n=5)  # legacy wholesale copy
    (space / CAP.BINDING).write_text(json.dumps(
        {"client": "beta-a", "root": str(root.resolve()),
         "synced_max_id": 5, "synced_max_ts": "2026-12-30T00:00:00Z",
         "synced_rows": 5}) + "\n")
    conn = sqlite3.connect(cap)  # capture prunes its top row after the copy
    conn.execute("DELETE FROM observations WHERE id = 5")
    conn.execute("DELETE FROM obs_fts WHERE rowid = 5")
    conn.commit(); conn.close()
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    assert _ids(dest) == [1, 2, 3, 4, 5]
    assert _watermark(dest)["synced_max_capture_id"] == 5
    _seed(cap, "Bash", n=1, start=5)  # capture id 6 is new
    CAP.cache_sync(root, "beta-a", space)  # not stranded by row 5
    assert _ids(dest) == [1, 2, 3, 4, 5, 6]
    assert _watermark(dest)["synced_max_capture_id"] == 6


def test_binding_mirror_ahead_of_watermark_refuses_untouched(root, tmp_path):
    """A mirror ahead of the in-database mark never happens legitimately,
    because the mirror is written last and the mark only advances."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    bound = json.loads((space / CAP.BINDING).read_text())
    bound["synced_max_id"] = 999
    (space / CAP.BINDING).write_text(json.dumps(bound) + "\n")
    dest_before = dest.read_bytes()
    binding_before = (space / CAP.BINDING).read_bytes()
    with pytest.raises(CommonsError):
        CAP.cache_sync(root, "beta-a", space)
    assert dest.read_bytes() == dest_before
    assert (space / CAP.BINDING).read_bytes() == binding_before


def test_inflated_mark_beyond_space_and_capture_after_prune_refuses(root, tmp_path):
    """A legitimate crash lag (mirror 3, mark 5, space rows 1 to 5, capture
    rows 4 and 5 pruned) does not prove an inflated mark: coverage must
    reach the mark itself, so 999 refuses untouched instead of being
    accepted on the strength of some append past the mirror."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    stale_binding = (space / CAP.BINDING).read_bytes()  # mirror says 3
    _seed(cap, "Bash", n=2, start=3)  # capture ids 4, 5
    CAP.cache_sync(root, "beta-a", space)
    assert _ids(dest) == [1, 2, 3, 4, 5]
    assert _watermark(dest)["synced_max_capture_id"] == 5
    (space / CAP.BINDING).write_bytes(stale_binding)  # crash before mirror
    conn = sqlite3.connect(cap)  # capture prunes the covered rows
    conn.execute("DELETE FROM observations WHERE id IN (4, 5)")
    conn.execute("DELETE FROM obs_fts WHERE rowid IN (4, 5)")
    conn.commit(); conn.close()
    conn = sqlite3.connect(dest)  # inflate the mark past space and capture
    conn.execute("UPDATE commons_cache_sync SET synced_max_capture_id = 999")
    conn.commit(); conn.close()
    dest_before = dest.read_bytes()
    binding_before = (space / CAP.BINDING).read_bytes()
    with pytest.raises(CommonsError):
        CAP.cache_sync(root, "beta-a", space)
    assert dest.read_bytes() == dest_before
    assert (space / CAP.BINDING).read_bytes() == binding_before
    assert _ids(dest) == [1, 2, 3, 4, 5]
    assert _watermark(dest)["synced_max_capture_id"] == 999
    assert json.loads((space / CAP.BINDING).read_text())["synced_max_id"] == 3


def test_legacy_crash_mark_above_space_max_reached_by_capture(root, tmp_path):
    """Legacy renumbered rows can leave the mark above the highest space
    id: a migration that crashed before rewriting the legacy binding is
    still accepted when the capture reaches past the mark and every row
    the mark covers is already in the space by content."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read", n=5)
    conn = sqlite3.connect(cap)
    conn.execute("DELETE FROM observations WHERE id = 1")
    conn.execute("DELETE FROM obs_fts WHERE rowid = 1")
    conn.commit(); conn.close()
    space = tmp_path / "space"
    _seed(space / "obs.db", "Read", n=4, start=1)  # contents of capture 2 to 5
    legacy_binding = json.dumps(
        {"client": "beta-a", "root": str(root.resolve())}) + "\n"
    (space / CAP.BINDING).write_text(legacy_binding)
    CAP.cache_sync(root, "beta-a", space)  # migration seeds the mark at 5
    dest = space / "obs.db"
    assert _ids(dest) == [1, 2, 3, 4]
    assert _watermark(dest)["synced_max_capture_id"] == 5
    (space / CAP.BINDING).write_text(legacy_binding)  # crash before mirror
    conn = sqlite3.connect(cap)  # capture prunes the mark row itself
    conn.execute("DELETE FROM observations WHERE id = 5")
    conn.execute("DELETE FROM obs_fts WHERE rowid = 5")
    conn.commit(); conn.close()
    _seed(cap, "Bash", n=1, start=5)  # capture id 6 is new
    result = CAP.cache_sync(root, "beta-a", space)
    assert result["added"] == 1
    assert _ids(dest) == [1, 2, 3, 4, 6]
    assert _watermark(dest)["synced_max_capture_id"] == 6


def test_malformed_binding_mirror_refuses_untouched(root, tmp_path):
    """A mirror mark that is not a non-negative integer is divergent:
    refuse without touching the destination or the binding."""
    cap = root / "capture" / "beta-a" / "obs.db"
    _seed(cap, "Read")
    space = tmp_path / "space"
    CAP.cache_sync(root, "beta-a", space)
    dest = space / "obs.db"
    dest_before = dest.read_bytes()
    for bad in ("3", -1, True, 3.5):
        bound = json.loads((space / CAP.BINDING).read_text())
        bound["synced_max_id"] = bad
        (space / CAP.BINDING).write_text(json.dumps(bound) + "\n")
        binding_before = (space / CAP.BINDING).read_bytes()
        with pytest.raises(CommonsError):
            CAP.cache_sync(root, "beta-a", space)
        assert dest.read_bytes() == dest_before
        assert (space / CAP.BINDING).read_bytes() == binding_before
