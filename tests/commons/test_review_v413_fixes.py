"""v4.13.0 review fixes that ship in this version: fullmatch validation, the
Linux-only refusal, the hook failure record, and the search perf test kept
out of the blocking gates."""
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conscio_commons import capture as CAP
from conscio_commons import page as P
from conscio_commons.errors import CommonsError

HERE = Path(__file__).resolve().parents[2]
WORKFLOWS = HERE / ".github" / "workflows"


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


def test_python_m_route_refuses_non_linux():
    """`python -m conscio_commons` runs __main__.py, which must refuse before it
    imports cli. The stub cli prints CLI-RAN if __main__ lets the run through."""
    code = (
        "import runpy, sys, types\n"
        "sys.platform = 'win32'\n"
        "stub = types.ModuleType('conscio_commons.cli')\n"
        "stub.main = lambda argv=None: print('CLI-RAN') or 0\n"
        "sys.modules['conscio_commons.cli'] = stub\n"
        "sys.argv = ['conscio_commons', 'status']\n"
        "runpy.run_module('conscio_commons', run_name='__main__', alter_sys=True)\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, cwd=str(HERE))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Linux" in r.stdout and "CLI-RAN" not in r.stdout


def test_hook_failure_leaves_durable_record(root, tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    rc = CAP.hook_main(["post-tool-use", "--root", str(root), "--client", "beta-a"])
    assert rc == 0  # fail open, never blocks the agent
    log = root / "capture" / "hook-failures.log"
    assert log.is_file() and "beta-a" in log.read_text()
    assert not (root / "capture" / "failed").exists()  # no failure spool


_PERF_SKIP = 'case "$f" in tests/commons/test_perf.py) continue ;; esac'


def _blocking_loop(workflow: str) -> str:
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    start = text.index("for f in tests/test_*.py tests/commons/test_*.py; do")
    return text[start:text.index("done", start)]


@pytest.mark.parametrize("workflow", ["ci.yml", "release.yml"])
def test_blocking_loop_skips_only_the_perf_test(workflow):
    """The search perf test stays out of the blocking gates; no other file is skipped."""
    loop = _blocking_loop(workflow)
    assert _PERF_SKIP in loop, workflow
    assert loop.count("continue") == 1, workflow


def test_commons_perf_job_runs_only_on_demand():
    """Manual only: the condition admits workflow_dispatch and nothing else, so
    push and pull_request skip the job. No continue-on-error: a failure shows red."""
    ci = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    job = ci["jobs"]["commons-perf"]
    assert job["if"] == "github.event_name == 'workflow_dispatch'"
    assert "continue-on-error" not in job
    assert any("python -m pytest tests/commons/test_perf.py" in s.get("run", "")
               for s in job["steps"])
