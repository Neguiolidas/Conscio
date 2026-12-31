"""v4.13.0 review fixes that ship in this version: fullmatch validation,
Linux-only refusal, capture pruning, hook failure record, and the search
perf test outside the blocking gates. Capture sync into a space is not
part of this version."""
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


def test_hook_failure_leaves_durable_record(root, tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    rc = CAP.hook_main(["post-tool-use", "--root", str(root), "--client", "beta-a"])
    assert rc == 0  # fail open, never blocks the agent
    log = root / "capture" / "hook-failures.log"
    assert log.is_file() and "beta-a" in log.read_text()
    assert not (root / "capture" / "failed").exists()  # no failure spool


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


def test_perf_test_outside_blocking_gates():
    """The search perf test must not block CI or release; the other
    Commons tests stay in both gates. It is measured and reported only,
    because shared runner speed varies too much to gate a release on a
    latency number."""
    for name in ("ci.yml", "release.yml"):
        text = (HERE / ".github" / "workflows" / name).read_text()
        assert "tests/commons/test_*.py" in text, name
        assert "test_perf.py" in text and "continue" in text, name
    ci = (HERE / ".github" / "workflows" / "ci.yml").read_text()
    assert "continue-on-error: true" in ci  # perf runs, never blocks
