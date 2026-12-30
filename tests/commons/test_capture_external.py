"""T-CAPTURE, T-EXTERNAL."""
import ast
import json
import os
import subprocess
from pathlib import Path

import pytest
from conftest import HERE, PYEXE, env_py, mk, run_cli, sync

from conscio_commons import capture as CAP
from conscio_commons import fsafe
from conscio_commons import writer as W

PKG = HERE / "conscio_commons"
WRITE_CALLS = {"rename", "replace", "write", "unlink", "mkdir", "makedirs", "rmtree", "write_bytes",
               "write_text", "connect", "open", "symlink", "chmod", "_insert_observation", "put_observation",
               "on_tool", "save"}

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
    "capture._plain_dir": "capture/<client>/ folder",
    "capture.on_tool": "capture/<client>/obs.db or <space>/obs.db (the client's single sink)",
    "capture._rows": "opens capture db",
    "capture._ro_connect": "opens an obs.db read-only (mode=ro)",
    "capture._capture_rows": "reads capture db read-only",
    "capture._capture_payload": "reads capture blobs/FTS read-only",
    "capture._space_state_snapshot": "copies destination to a snapshot, reads the copy",
    "capture.cache_sync": "appends to <space>/obs.db + binding mirror; never replaces",
    "capture.hook_main": "delegates failure record to _spool_failure",
    "capture._spool_failure": "capture/hook-failures.log + capture/failed/ spool on failure",
    "api.Commons._submit": "queue/",
    "api.Commons.rebuild": "index/ (derived)",
    "api.Identity.from_storage": "identity dir",
    "cli.main": "commons.yaml via config.save; key storage dir",
    "space_import.import_space": "opens the space read-only",
    # false positives of a name-based AST scan, reviewed:
    "capture.sink_dir": "creates the client's sink folder",
    "capture.on_event": "deepminer handler -> the client's single sink",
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


def test_capture_single_sink(root, tmp_path):
    space = tmp_path / "space"
    r = run_cli(root, "client-set", "--client", "beta-a", "--sink", "commons")
    assert r.returncode == 0, r.stdout
    pay = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": {"stdout": "a\nb"},
           "session_id": "s1", "cwd": str(tmp_path)}
    p = _hook(root, "beta-a", space, pay)
    assert p.returncode == 0 and p.stderr == "", p.stderr
    p = _hook(root, "beta-a", space, dict(pay, tool_name="Read"), "post-tool-use-failure")
    assert p.returncode == 0 and p.stderr == "", p.stderr
    cap = root / "capture" / "beta-a" / "obs.db"
    assert count(cap) == 2 and count(space / "obs.db") == 0                        # 1 tool call = 1 record, 0 local
    rows = CAP.dump(cap)
    assert rows[1][0] == "Read!failed"
    r = run_cli(root, "cache-sync", "--client", "beta-a", "--space", str(space))
    assert r.returncode == 0, r.stdout
    assert CAP.dump(space / "obs.db") == rows
    os.unlink(space / "obs.db")
    assert run_cli(root, "cache-sync", "--client", "beta-a", "--space", str(space)).returncode == 0
    assert CAP.dump(space / "obs.db") == rows                                       # delete + resync = same
    # the stock recall reads the cache
    from conscio import obsstore
    conn = obsstore.connect(space / "obs.db")
    try:
        assert obsstore.read_observation(conn, 1)["input"] == json.dumps({"command": "ls"})
    finally:
        conn.close()


def test_capture_compaction_goes_to_the_same_sink(root, tmp_path):
    """Gap found in v4.13: compaction records must follow the sink, or cache-sync would drop them."""
    space = tmp_path / "space"
    run_cli(root, "client-set", "--client", "cc", "--sink", "commons")
    _hook(root, "cc", space, {"tool_name": "Bash", "session_id": "s9"})
    p = _hook(root, "cc", space, {"session_id": "s9"}, "pre-compact")
    assert p.returncode == 0 and p.stderr == "" and p.stdout.strip()              # the summariser steer still goes out
    p = _hook(root, "cc", space, {"session_id": "s9", "compact_summary": "resumo da sessão"}, "post-compact")
    assert p.returncode == 0 and p.stderr == ""
    cap = root / "capture" / "cc" / "obs.db"
    tools = [r[0] for r in CAP.dump(cap)]
    assert tools == ["Bash", "compact-boundary", "compact-summary"] and count(space / "obs.db") == 0
    assert run_cli(root, "cache-sync", "--client", "cc", "--space", str(space)).returncode == 0
    assert [r[0] for r in CAP.dump(space / "obs.db")] == tools


def test_capture_local_sink_unchanged(root, tmp_path):
    space = tmp_path / "space"
    run_cli(root, "client-set", "--client", "codex", "--sink", "local")
    p = _hook(root, "codex", space, {"tool_name": "Bash", "tool_input": "x", "session_id": "s"})
    assert p.returncode == 0 and p.stderr == ""
    assert count(space / "obs.db") == 1 and not (root / "capture" / "codex").exists()


def test_capture_outside_writer_lock(root, tmp_path):
    """R3: capture never waits for the writer lock."""
    run_cli(root, "client-set", "--client", "c1", "--sink", "commons")
    lk = W.WriterLock(root)
    assert lk.try_acquire()
    try:
        p = _hook(root, "c1", tmp_path / "s", {"tool_name": "Bash", "session_id": "s"})
        assert p.returncode == 0 and p.stderr == ""
    finally:
        lk.release()
    assert count(root / "capture" / "c1" / "obs.db") == 1


def test_capture_symlinked_client_dir(root, tmp_path):
    run_cli(root, "client-set", "--client", "c2", "--sink", "commons")
    (tmp_path / "alvo").mkdir()
    (root / "capture" / "c2").symlink_to(tmp_path / "alvo")
    p = _hook(root, "c2", tmp_path / "s", {"tool_name": "Bash", "session_id": "s"})
    assert "symlink" in p.stderr and not (tmp_path / "alvo" / "obs.db").exists()


def test_hooks_example_replaces_deepminer():
    h = json.loads((HERE / "docs" / "commons-hooks.example.json").read_text())
    for ev in ("PostToolUse", "PostToolUseFailure", "PreCompact", "PostCompact"):
        cmds = [x["command"] for m in h["hooks"][ev] for x in m["hooks"]]
        assert not any("conscio_deepminer" in c for c in cmds)
        assert sum("conscio_commons capture" in c for c in cmds) == 1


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
