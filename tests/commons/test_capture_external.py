"""T-CAPTURE, T-EXTERNAL."""
import ast
import json
import subprocess
from pathlib import Path

import pytest
from conftest import HERE, PYEXE, env_py, mk, sync

from conscio_commons import capture as CAP
from conscio_commons import fsafe
from conscio_commons import writer as W

PKG = HERE / "conscio_commons"
WRITE_CALLS = {"rename", "replace", "write", "unlink", "mkdir", "makedirs", "rmtree", "write_bytes",
               "write_text", "connect", "open", "symlink", "chmod", "_insert_observation", "put_observation", "save"}

# Every function that may write anything, and where. Only fsafe._write_atomic writes into wiki/ (guard; the
# runtime check inside _write_atomic is the proof). capture/ is per-client SQLite outside the lock (R3).
ALLOWED = {
    "fsafe._write_atomic": "wiki/ (THE write)",
    "fsafe._open_dir_chain": "mkdir of page folders, called only by _write_atomic (create=True)",
    "fsafe.read_bytes": "opens read-only",
    "writer._queue_write": "queue/",
    "writer.state_db": "state/writer.db",
    "writer.git_env": "state/githome",
    "writer.WriterLock.try_acquire": ".writer.lock",
    "writer.init_root": "layout at init",
    "writer.Writer.open_index": "index/ (derived)",
    "writer.Writer.drain": "queue/ done + pending cleanup",
    "writer.read_ledger": "opens read-only",
    "index.Index.__init__": "index/ (derived)",
    "config.save": "commons.yaml",
    "capture.record": "creates the space folder; the deepminer handler writes <space>/obs.db (outside the writer lock)",
    "capture._rows": "opens capture db",
    "capture._log_failure": "capture/hook-failures.log on failure",
    "api.Commons._submit": "queue/",
    "api.Commons.rebuild": "index/ (derived)",
    "api.Identity.from_storage": "identity dir",
    "cli.main": "commons.yaml via config.save; key storage dir",
    "space_import.import_space": "opens the space read-only",
    # false positives of a name-based AST scan, reviewed:
    "cli._out": "sys.stdout.write",
    "mcp.main": "sys.stdout.write",
    "mcp.Server.call": "delegates to Commons.write (queue)",
    "index.Index._match": "str.replace",
}


def write_sites():
    found = set()
    for f in sorted(PKG.glob("*.py")):
        mod = f.stem
        tree = ast.parse(f.read_text())

        def visit(node, prefix, mod=mod):
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, ast.ClassDef):
                    visit(ch, prefix + [ch.name])
                elif isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = ".".join([mod] + prefix + [ch.name])
                    for n in ast.walk(ch):
                        if isinstance(n, ast.Call):
                            fn = n.func
                            attr = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else None
                            if attr in WRITE_CALLS:
                                if attr == "open" and isinstance(fn, ast.Name):
                                    continue
                                found.add(name)
                                break
                else:
                    visit(ch, prefix)
        visit(tree, [])
    return found


def test_capture_ast_guard():
    found = write_sites()
    extra = found - set(ALLOWED)
    assert not extra, f"new write sites need review: {sorted(extra)}"
    src = (PKG / "writer.py").read_text() + (PKG / "api.py").read_text() + (PKG / "index.py").read_text()
    assert "wiki" not in "".join(l for l in src.splitlines() if "write_bytes" in l or "write_text" in l)


def test_write_atomic_runtime_check(root):
    with pytest.raises(AssertionError, match="without holding"):
        fsafe._write_atomic(root, "lessons/x.md", b"x")
    lk = W.WriterLock(root)
    assert lk.try_acquire()
    try:
        for bad in ("../fora.md", "lessons/../../fora.md", "/abs.md", "lessons//x.md"):
            with pytest.raises(AssertionError):
                fsafe._write_atomic(root, bad, b"x")
        assert not (root / "fora.md").exists() and not (root.parent / "fora.md").exists()
        fsafe._write_atomic(root, "lessons/ok/x.md", b"ok")
        assert (root / "wiki" / "lessons" / "ok" / "x.md").read_bytes() == b"ok"
    finally:
        lk.release()
    with pytest.raises(AssertionError):
        fsafe._write_atomic(root, "lessons/ok/y.md", b"x")
    other = root.parent / "outra"
    W.init_root(other)
    lk = W.WriterLock(other)
    assert lk.try_acquire()
    try:
        with pytest.raises(AssertionError, match="without holding"):
            fsafe._write_atomic(root, "lessons/ok/z.md", b"x")          # lock of another root does not count
    finally:
        lk.release()


def _hook(root, client, space, payload, event="post-tool-use"):
    return subprocess.run([PYEXE, "-m", "conscio_commons", "capture", event, "--root", str(root),
                           "--client", client, "--space", str(space)], input=json.dumps(payload),
                          capture_output=True, text=True, env=env_py(), cwd=str(HERE))


def count(db):
    if not Path(db).exists():
        return 0
    import sqlite3
    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT count(*) FROM observations").fetchone()[0]
    finally:
        c.close()


PAY = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": {"stdout": "a\nb"},
       "session_id": "s1", "cwd": "/"}


def test_capture_writes_to_the_space(root, tmp_path):
    space = tmp_path / "space"
    p = _hook(root, "beta-a", space, PAY)
    assert p.returncode == 0 and p.stderr == "", p.stderr
    p = _hook(root, "beta-a", space, dict(PAY, tool_name="Read"), "post-tool-use-failure")
    assert p.returncode == 0 and p.stderr == "", p.stderr
    assert count(space / "obs.db") == 2                                  # 1 tool call = 1 record
    assert CAP.dump(space / "obs.db")[1][0] == "Read!failed"
    assert not (root / "capture" / "beta-a").exists()


def test_compaction_records_go_to_the_space(root, tmp_path):
    space = tmp_path / "space"
    _hook(root, "cc", space, {"tool_name": "Bash", "session_id": "s9"})
    p = _hook(root, "cc", space, {"session_id": "s9"}, "pre-compact")
    assert p.returncode == 0 and p.stderr == "" and p.stdout.strip()              # the summariser steer still goes out
    p = _hook(root, "cc", space, {"session_id": "s9", "compact_summary": "resumo da sessão"}, "post-compact")
    assert p.returncode == 0 and p.stderr == ""
    tools = [r[0] for r in CAP.dump(space / "obs.db")]
    assert tools == ["Bash", "compact-boundary", "compact-summary"]


def test_leftover_sink_key_is_ignored(root, tmp_path):
    """A commons.yaml from before the client registry was removed still loads; its capture lands in the space."""
    from conscio_commons import config as C
    with (root / "commons.yaml").open("a", encoding="utf-8") as fh:  # append keeps the 0600 mode and owner
        fh.write("clients:\n  beta-a:\n    sink: commons\n")
    assert "sink: commons" in (root / "commons.yaml").read_text(encoding="utf-8")
    assert C.load(root).host_id
    space = tmp_path / "space"
    p = _hook(root, "beta-a", space, PAY)
    assert p.returncode == 0 and p.stderr == "", p.stderr
    assert count(space / "obs.db") == 1 and not (root / "capture" / "beta-a").exists()


def test_capture_outside_writer_lock(root, tmp_path):
    """R3: capture never waits for the writer lock."""
    space = tmp_path / "s"
    lk = W.WriterLock(root)
    assert lk.try_acquire()
    try:
        p = _hook(root, "c1", space, {"tool_name": "Bash", "session_id": "s"})
        assert p.returncode == 0 and p.stderr == ""
    finally:
        lk.release()
    assert count(space / "obs.db") == 1


def test_hooks_example_matches_the_code():
    h = json.loads((HERE / "docs" / "commons-hooks.example.json").read_text())
    for ev in ("PostToolUse", "PostToolUseFailure", "PreCompact", "PostCompact"):
        cmds = [x["command"] for m in h["hooks"][ev] for x in m["hooks"]]
        assert not any("conscio_deepminer" in c for c in cmds)
        commons = [c for c in cmds if "conscio_commons capture" in c]
        assert len(commons) == 1
        assert commons[0].split("conscio_commons capture ")[1].split()[0] in CAP.EVENTS
        assert all(flag in commons[0] for flag in ("--root", "--client", "--space"))


# ── T-EXTERNAL ─────────────────────────────────────────────────────────────
def test_external_edits(cm, root, tmp_path):
    mk(cm, "lessons/e/valida", "texto original quartzo\n")
    mk(cm, "lessons/e/carimbo", "outro texto quartzo\n")
    mk(cm, "lessons/e/ok", "intacta quartzo\n")
    w = root / "wiki" / "lessons" / "e"
    (w / "valida.md").write_bytes((w / "valida.md").read_bytes().replace(b"original", b"editado"))
    (w / "carimbo.md").write_bytes((w / "carimbo.md").read_bytes().replace(b'confianca: "asserted"',
                                                                         b'confianca: "measured"'))
    (w / "yaml.md").write_bytes(b"---\ncommons: 1\nid: [\n---\nquartzo\n")
    (w / "v2.md").write_bytes(b'---\ncommons: 2\nid: "lessons/e/v2"\n---\nquartzo\n')
    (w / "bom.md").write_bytes(b"\xef\xbb\xbf" + (w / "ok.md").read_bytes())
    (w / "semfm.md").write_bytes(b"quartzo sem frontmatter\n")
    (w / "link.md").symlink_to(tmp_path)
    (w / "Maiuscula.md").write_bytes((w / "ok.md").read_bytes())
    sync(root)
    st = cm.status()["result"]
    assert st["editadas_fora"] == ["lessons/e/carimbo", "lessons/e/valida"]
    inval = {p["id"]: p["code"] for p in st["paginas_invalidas"]}
    assert inval == {"lessons/e/yaml": "bad_yaml", "lessons/e/v2": "commons_unsupported",
                     "lessons/e/bom": "bad_format", "lessons/e/semfm": "no_frontmatter",
                     "lessons/e/link": "symlink_refused", "lessons/e/Maiuscula": "bad_id"}
    hits = {h["id"]: h for h in cm.search("quartzo")["result"]["hits"]}
    assert set(hits) == {"lessons/e/valida", "lessons/e/carimbo", "lessons/e/ok"}
    assert hits["lessons/e/carimbo"]["editada_fora"] and hits["lessons/e/carimbo"]["confianca"] == "none"
    assert hits["lessons/e/valida"]["editada_fora"] and not hits["lessons/e/ok"]["editada_fora"]
    assert cm.read("lessons/e/carimbo")["result"]["editada_fora"] is True
    # the sync goes on: a new valid page still lands
    assert mk(cm, "lessons/e/depois", "quartzo\n")["ok"]
    # rewriting through the writer clears the flag
    cur = cm.read("lessons/e/valida")["result"]
    assert cm.write("lessons/e/valida", cur["declarado"], cur["corpo"], expected_version=1)["ok"]
    assert "lessons/e/valida" not in cm.status()["result"]["editadas_fora"]


# ── v4.13.1: an empty or blank --root never writes into the cwd ────────────
def _hook_in(cwd, root, text, space=None):
    argv = [PYEXE, "-m", "conscio_commons", "capture", "post-tool-use", "--root", root, "--client", "beta-a"]
    if space is not None:
        argv += ["--space", str(space)]
    return subprocess.run(argv, input=text, capture_output=True, text=True, env=env_py(), cwd=str(cwd), timeout=60)


@pytest.mark.parametrize("root", ["", "   ", "\t"])
def test_capture_failure_with_blank_root_writes_no_log(tmp_path, root):
    cwd = tmp_path / "project"
    cwd.mkdir()
    p = _hook_in(cwd, root, "not json")
    assert p.returncode == 0
    assert "commons capture: JSONDecodeError" in p.stderr
    assert "no failure log written: --root is empty or not set" in p.stderr
    assert list(cwd.iterdir()) == []


def test_capture_success_with_empty_root_lands_in_space(tmp_path):
    cwd = tmp_path / "project"
    cwd.mkdir()
    space = tmp_path / "space"
    p = _hook_in(cwd, "", json.dumps(PAY), space)
    assert p.returncode == 0 and p.stderr == "", p.stderr
    assert count(space / "obs.db") == 1
    assert list(cwd.iterdir()) == []


def test_capture_failure_with_explicit_dot_root_still_logs(tmp_path):
    cwd = tmp_path / "project"
    cwd.mkdir()
    p = _hook_in(cwd, ".", "not json")
    assert p.returncode == 0 and "no failure log" not in p.stderr
    assert "beta-a post-tool-use" in (cwd / "capture" / "hook-failures.log").read_text()


@pytest.mark.parametrize("space", ["", "   "])
def test_capture_blank_space_counts_as_missing_and_logs_to_root(tmp_path, space):
    cwd = tmp_path / "project"
    cwd.mkdir()
    root = tmp_path / "commons"
    p = _hook_in(cwd, str(root), json.dumps(PAY), space)
    assert p.returncode == 0, p.stderr
    assert "capture needs --space" in p.stderr
    assert "capture needs --space" in (root / "capture" / "hook-failures.log").read_text()
    assert list(cwd.iterdir()) == []


@pytest.mark.parametrize("space", ["", "   "])
def test_capture_blank_space_and_root_writes_nothing(tmp_path, space):
    cwd = tmp_path / "project"
    cwd.mkdir()
    p = _hook_in(cwd, "", json.dumps(PAY), space)
    assert p.returncode == 0
    assert "capture needs --space" in p.stderr and "no failure log written: --root is empty or not set" in p.stderr
    assert list(cwd.iterdir()) == []
