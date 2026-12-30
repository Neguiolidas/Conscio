"""T-CAS, T-IDEMP, T-QUEUE, T-GIT, T-CRASH, T-CONC."""
import json
import os
import subprocess

import pytest
from conftest import HERE, PYEXE, code, env_py, ident, mk, run_cli, upd

from conscio_commons import writer as W
from conscio_commons.api import Commons, new_request_id


def git(root, *a):
    return subprocess.run(["git", *a], cwd=root / "wiki", capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1"})


def put_req(cm, pid, corpo, **kw):
    r = {"kind": "put", "page_id": pid, "declarado": {"commons": 1, "id": pid, "tipo": pid.split("/")[0][:-1],
                                                       "titulo": "t", "origem": "agent"},
         "corpo": corpo, "via": "mcp", "human": False, "autor": cm.identity.autor,
         "autor_rotulo": cm.identity.rotulo, "autor_ignored": False, "request_id": new_request_id()}
    r.update(kw)
    return r


def enqueue(root, name, obj):
    p = root / "queue" / "pending" / name
    p.write_bytes(obj if isinstance(obj, bytes) else json.dumps(obj).encode())
    return name


def done(root, name):
    return json.loads((root / "queue" / "done" / name).read_bytes())


# ── T-CAS ──────────────────────────────────────────────────────────────────
def test_cas(cm, root):
    mk(cm, "lessons/k/a")
    e = cm.write("lessons/k/a", {"titulo": "t", "origem": "agent"}, "x", create_only=True)
    assert code(e) == "exists" and e["error"]["retryable"] is False
    assert upd(cm, "lessons/k/a", "v2\n")["ok"]
    e = cm.write("lessons/k/a", {"titulo": "t", "origem": "agent"}, "x", expected_version=1)
    assert code(e) == "version_mismatch"
    assert e["error"]["retryable"] is False and e["error"]["action"] == "reread"
    assert e["error"]["current_versao"] == 2 and e["error"]["current_etag"] == cm.read("lessons/k/a")["result"]["etag"]
    e = cm.write("lessons/k/nada", {"titulo": "t", "origem": "agent"}, "x", expected_version=1)
    assert code(e) == "not_found"
    assert code(cm.write("lessons/k/a", {"titulo": "t", "origem": "agent"}, "x")) == "precondition_required"


def test_cas_deterministic_conflict_in_one_batch(cm, root):
    mk(cm, "lessons/k/b")
    n1 = enqueue(root, "00000000000000000001-a.json", put_req(cm, "lessons/k/b", "primeiro\n", expected_version=1))
    n2 = enqueue(root, "00000000000000000002-b.json", put_req(cm, "lessons/k/b", "segundo\n", expected_version=1))
    assert W.try_drain(root)
    assert done(root, n1)["ok"] and done(root, n1)["result"]["versao"] == 2
    e = done(root, n2)
    assert e["error"]["code"] == "version_mismatch" and e["error"]["current_versao"] == 2
    assert cm.read("lessons/k/b")["result"]["corpo"] == "primeiro\n"


# ── T-IDEMP [B3] ───────────────────────────────────────────────────────────
def test_idempotency(cm):
    r1 = cm.write("lessons/i/a", {"titulo": "t", "origem": "agent"}, "x\n", create_only=True, request_id="req-aaaa-1")
    assert r1["ok"] and r1["result"]["versao"] == 1
    assert upd(cm, "lessons/i/a", "v2\n")["ok"]
    r2 = cm.write("lessons/i/a", {"titulo": "t", "origem": "agent"}, "x\n", create_only=True, request_id="req-aaaa-1")
    assert r2["ok"] and r2["result"] == {"id": "lessons/i/a", "versao": 1}
    assert [w["code"] for w in r2["warnings"]] == ["already_applied"]
    r3 = cm.write("lessons/i/a", {"titulo": "t", "origem": "agent"}, "OUTRO\n", create_only=True, request_id="req-aaaa-1")
    assert code(r3) == "duplicate_request" and r3["error"]["retryable"] is False
    assert cm.read("lessons/i/a")["result"]["carimbo"]["versao"] == 2
    assert code(cm.write("lessons/i/b", {"titulo": "t", "origem": "agent"}, "x", create_only=True,
                         request_id="curta")) == "bad_field"


# ── T-QUEUE ────────────────────────────────────────────────────────────────
def test_queue_order_garbage_and_one_commit(cm, root):
    mk(cm, "lessons/q/seed")
    before = git(root, "rev-list", "--count", "HEAD").stdout.strip()
    names = [enqueue(root, "00000000000000000003-c.json", put_req(cm, "lessons/q/c", "c\n", create_only=True)),
             enqueue(root, "00000000000000000001-a.json", put_req(cm, "lessons/q/a", "a\n", create_only=True)),
             enqueue(root, "00000000000000000002-lixo.json", b"{nao e json"),
             enqueue(root, "00000000000000000004-lista.json", b"[1,2]"),
             enqueue(root, "00000000000000000005-d.json", put_req(cm, "lessons/q/a", "a2\n", expected_version=1))]
    assert W.try_drain(root)
    assert done(root, names[2])["error"]["code"] == "bad_request"
    assert done(root, names[3])["error"]["code"] == "bad_request"
    assert done(root, names[4])["result"]["versao"] == 2                         # a (1) applied before d (5)
    assert int(git(root, "rev-list", "--count", "HEAD").stdout) == int(before) + 1
    msg = git(root, "log", "-1", "--format=%B").stdout
    tr = [l for l in msg.splitlines() if l.startswith("Commons-Request:")]
    assert [t.split(" ", 2)[2] for t in tr] == ["lessons/q/a v1", "lessons/q/c v1", "lessons/q/a v2"]   # queue-name order
    assert git(root, "fsck", "--strict").returncode == 0
    assert os.listdir(root / "queue" / "pending") == []


# ── T-GIT [B6] ─────────────────────────────────────────────────────────────
def test_git_identity_hostile_config(cm, root, tmp_path, monkeypatch):
    home = tmp_path / "evilhome"
    (home / "hooks").mkdir(parents=True)
    (home / "hooks" / "pre-commit").write_text("#!/bin/sh\nexit 1\n")
    os.chmod(home / "hooks" / "pre-commit", 0o755)
    (home / ".gitconfig").write_text(f"[user]\n name = Evil\n email = evil@x\n[commit]\n gpgsign = true\n"
                                     f"[core]\n hooksPath = {home / 'hooks'}\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Evil Env")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "evil@env")
    # hostile repo-local config too
    subprocess.run(["git", "config", "user.name", "Local Evil"], cwd=root / "wiki", check=True)
    subprocess.run(["git", "config", "core.hooksPath", str(home / "hooks")], cwd=root / "wiki", check=True)
    r = mk(cm, "lessons/g/a")
    assert r["ok"]
    out = git(root, "log", "-1", "--format=%an|%ae|%cn|%ce|%G?").stdout.strip()
    cfg_host = W.C.load(root).host_id
    assert out == f"conscio-commons|commons@{cfg_host}.invalid|conscio-commons|commons@{cfg_host}.invalid|N"


def test_git_push_and_divergence(cm, root, tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    mk(cm, "lessons/g/a")
    r = run_cli(root, "push", "--remote", str(bare))
    assert r.returncode == 0, r.stdout + r.stderr
    head = git(root, "rev-parse", "HEAD").stdout.strip()
    assert subprocess.run(["git", "--git-dir", str(bare), "rev-parse", "main"], capture_output=True,
                          text=True).stdout.strip() == head
    # hand commit on top is a descendant: fine
    (root / "wiki" / "notas.txt").write_text("x")
    git(root, "add", "notas.txt")
    git(root, "-c", "user.name=h", "-c", "user.email=h@h", "commit", "-qm", "manual")
    assert mk(cm, "lessons/g/b")["ok"]
    # rewriting history under the writer -> wiki_divergente, nothing written
    git(root, "-c", "user.name=h", "-c", "user.email=h@h", "commit", "-q", "--amend", "-m", "reescrito")
    e = cm.write("lessons/g/c", {"titulo": "t", "origem": "agent"}, "x\n", create_only=True)
    assert code(e) == "wiki_divergente"
    assert not (root / "wiki" / "lessons" / "g" / "c.md").exists()
    assert os.listdir(root / "queue" / "pending") == []


# ── T-CRASH ────────────────────────────────────────────────────────────────
CRASH_SCRIPT = r"""
import sys, json
from conscio_commons.api import Commons, Identity
root, pid, rid, autor = sys.argv[1:5]
cm = Commons(root, Identity(autor, "crash@h"), via="mcp")
r = cm.write(pid, {"titulo": "t", "origem": "agent"}, "corpo crash\n", create_only=True, request_id=rid)
print(json.dumps(r))
"""


@pytest.mark.parametrize("point", ["after_file", "after_ledger", "after_commit"])
def test_crash_points(cm, root, point):
    mk(cm, "lessons/x/antes")
    rid = f"crash-{point}"
    p = subprocess.run([PYEXE, "-c", CRASH_SCRIPT, str(root), "lessons/x/p", rid, cm.identity.autor],
                       env=env_py(**{W.CRASH_ENV: point}), capture_output=True, text=True, cwd=str(HERE))
    assert p.returncode == 77, (p.stdout, p.stderr)
    # the client retries with the same key and payload: no false conflict, no duplicate version
    r = cm.write("lessons/x/p", {"titulo": "t", "origem": "agent"}, "corpo crash\n", create_only=True, request_id=rid)
    assert r["ok"], r
    assert r["result"]["versao"] == 1
    rd = cm.read("lessons/x/p")["result"]
    assert rd["carimbo"]["versao"] == 1 and rd["corpo"] == "corpo crash\n" and rd["editada_fora"] is False
    assert git(root, "status", "--porcelain").stdout.strip() == ""                 # everything committed
    assert git(root, "fsck", "--strict").returncode == 0
    log = git(root, "log", "--format=%B").stdout
    assert log.count("lessons/x/p v1") <= 1
    assert os.listdir(root / "queue" / "pending") == []
    st = cm.status()["result"]
    assert st["editadas_fora"] == [] and st["pages"] == 2


def test_crash_after_file_recovery_answer(cm, root):
    """After a crash right after the file write, the retry is answered already_applied (from carimbo.escrita)."""
    rid = "crash-af-2"
    subprocess.run([PYEXE, "-c", CRASH_SCRIPT, str(root), "lessons/x/q", rid, cm.identity.autor],
                   env=env_py(**{W.CRASH_ENV: "after_file"}), capture_output=True, text=True, cwd=str(HERE))
    assert (root / "wiki" / "lessons" / "x" / "q.md").exists()
    r = cm.write("lessons/x/q", {"titulo": "t", "origem": "agent"}, "corpo crash\n", create_only=True, request_id=rid)
    assert r["ok"] and "already_applied" in [w["code"] for w in r["warnings"]]


def test_crash_recovery_commit(cm, root):
    rid = "crash-al-3"
    subprocess.run([PYEXE, "-c", CRASH_SCRIPT, str(root), "lessons/x/r", rid, cm.identity.autor],
                   env=env_py(**{W.CRASH_ENV: "after_ledger"}), capture_output=True, text=True, cwd=str(HERE))
    assert git(root, "status", "--porcelain").stdout.strip() != ""
    os.unlink(next((root / "queue" / "pending").iterdir()))         # client gave up; the writer still recovers
    assert Commons(root, ident()).sync()["ok"]
    assert git(root, "status", "--porcelain").stdout.strip() == ""
    assert "Commons-Recovery" in git(root, "log", "-1", "--format=%B").stdout


# ── T-CONC [C6] ────────────────────────────────────────────────────────────
WORKER = r"""
import sys, json
from conscio_commons.api import Commons, Identity
import uuid
root, n = sys.argv[1], int(sys.argv[2])
cm = Commons(root, Identity(f"agent:{uuid.uuid4()}", "w@h"), via="mcp")
conflicts = 0
for _ in range(n):
    while True:
        cur = cm.read("lessons/conc/contador")["result"]
        v = int(cur["corpo"].strip())
        r = cm.write("lessons/conc/contador", cur["declarado"], f"{v + 1}\n", expected_version=cur["carimbo"]["versao"])
        if r["ok"]:
            break
        assert r["error"]["code"] == "version_mismatch", r
        conflicts += 1
print(conflicts)
"""


def test_concurrency_exact(cm, root):
    mk(cm, "lessons/conc/contador", "0\n")
    procs = [subprocess.Popen([PYEXE, "-c", WORKER, str(root), "25"], env=env_py(), cwd=str(HERE),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(8)]
    outs = [p.communicate(timeout=100) for p in procs]
    assert all(p.returncode == 0 for p in procs), outs
    conflicts = sum(int(o[0].strip()) for o in outs)
    r = cm.read("lessons/conc/contador")["result"]
    assert r["corpo"] == "200\n" and r["carimbo"]["versao"] == 201
    assert conflicts >= 0
    print(f"T-CONC conflicts (informative): {conflicts}")
    assert git(root, "fsck", "--strict").returncode == 0


def test_second_process_does_not_drain_while_locked(cm, root):
    lk = W.WriterLock(root)
    assert lk.try_acquire()
    try:
        out = subprocess.run([PYEXE, "-c", ("import sys; from conscio_commons import writer as W; "
                              "print(W.try_drain(sys.argv[1]))"), str(root)], env=env_py(), cwd=str(HERE),
                             capture_output=True, text=True)
        assert out.stdout.strip() == "False", out.stderr
        os.environ["COMMONS_WRITER_WAIT_S"] = "0.3"
        e = cm.write("lessons/conc/x", {"titulo": "t", "origem": "agent"}, "x", create_only=True)
        assert code(e) == "writer_timeout" and e["error"]["retryable"] is True
    finally:
        lk.release()
