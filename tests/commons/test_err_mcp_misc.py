"""T-ERR, T-MCP, T-ZERO-LLM, T-IMPORT-FID, T-CS-DIVERGE, config (R4)."""
import ast
import hashlib
import json
import os
import shutil
import socket
import subprocess

import pytest
from conftest import HERE, PYEXE, code, env_py, ident, mk, run_cli

from conscio_commons import errors as E
from conscio_commons import writer as W
from conscio_commons.api import Commons
from conscio_commons.mcp import Server

F = {"titulo": "t", "origem": "agent"}


def _git(root, *a):
    subprocess.run(["git", "-c", "user.name=h", "-c", "user.email=h@h", *a], cwd=root / "wiki", check=True,
                   capture_output=True)


def s_exists(root, cm):
    mk(cm, "lessons/e/a")


def s_divergent(root, cm):
    mk(cm, "lessons/e/a")
    _git(root, "commit", "-q", "--amend", "-m", "reescrito")


def s_unreadable(root, cm):
    mk(cm, "lessons/e/a")
    (root / "wiki/lessons/e/a.md").write_bytes(b"---\ncommons: 1\nid: [\n---\n")


def s_badfile(content):
    def f(root, cm):
        (root / "wiki/lessons/e").mkdir(parents=True, exist_ok=True)
        (root / "wiki/lessons/e/a.md").write_bytes(content)
    return f


def s_symlink(root, cm):
    (root / "wiki/lessons/e").mkdir(parents=True, exist_ok=True)
    (root / "wiki/lessons/e/a.md").symlink_to("/etc/hostname")


def s_insecure(root, cm):
    os.chmod(root / "commons.yaml", 0o644)


def s_noindex(root, cm):
    mk(cm, "lessons/e/a")
    shutil.rmtree(root / "index")


def s_dup(root, cm):
    cm.write("lessons/e/a", F, "x\n", create_only=True, request_id="dup-key-123")


def s_rule_ev(root, cm):
    mk(cm, "lessons/e/a")


def s_decision(root, cm):
    mk(cm, "decisions/e/d")


def s_gitfail(root, cm):
    if os.geteuid() == 0:
        pytest.skip("root ignores chmod, git_failed cannot be forced")
    mk(cm, "lessons/e/a")
    os.chmod(root / "wiki/.git/objects", 0o500)
    for d in (root / "wiki/.git/objects").iterdir():
        if d.is_dir():
            os.chmod(d, 0o500)


def w(pid="lessons/e/a", fields=None, corpo="x\n", **pre):
    a = {"page_id": pid, "corpo": corpo, **(fields if fields is not None else F)}
    if "expected_version" not in pre:
        pre = {"create_only": True, **pre}
    a.update(pre)
    return ("commons_write", a)


SCENARIOS = {
    "bad_id": (None, w(pid="lessons/../x")),
    "bad_field": (None, w(fields=dict(F, novo=1))),
    "bad_origem": (None, w(fields={"titulo": "t", "origem": "robo"})),
    "bad_confianca": (None, w(fields=dict(F, confianca_teto="alta"))),
    "tipo_mismatch": (None, w(fields=dict(F, tipo="rule"))),
    "id_mismatch": (None, w(fields=dict(F, id="lessons/e/b"))),
    "bad_body": (None, w(corpo="a\x00b")),
    "commons_unsupported": (None, w(fields=dict(F, commons=2))),
    "exists": (s_exists, w()),
    "version_mismatch": (s_exists, w(expected_version=7)),
    "not_found": (None, w(expected_version=1)),
    "too_large": (None, w(corpo="x" * (256 * 1024 + 1))),
    "needs_evidence": (None, w(pid="rules/e/r")),
    "rule_from_tool_result": (s_rule_ev, w(pid="rules/e/r", fields={"titulo": "t", "origem": "tool_result",
                                                                     "evidencia": ["lessons/e/a"]})),
    "origem_not_allowed": (None, w(fields={"titulo": "t", "origem": "human"})),
    "supersede_target_missing": (None, w(fields=dict(F, substitui=["lessons/e/zz"]))),
    "supersede_cross_type": (s_decision, w(fields=dict(F, substitui=["decisions/e/d"]))),
    "supersede_cycle": (None, w(fields=dict(F, substitui=["lessons/e/a"]))),
    "precondition_required": (None, ("commons_write", {"page_id": "lessons/e/a", "corpo": "x", **F})),
    "duplicate_request": (s_dup, w(corpo="outro\n", request_id="dup-key-123")),
    "symlink_refused": (s_symlink, ("commons_read", {"page_id": "lessons/e/a"})),
    "bad_yaml": (s_badfile(b"---\ncommons: 1\nid: [\n---\n"), ("commons_read", {"page_id": "lessons/e/a"})),
    "no_frontmatter": (s_badfile(b"sem frontmatter\n"), ("commons_read", {"page_id": "lessons/e/a"})),
    "bad_format": (s_badfile(b"\xef\xbb\xbf---\n---\n"), ("commons_read", {"page_id": "lessons/e/a"})),
    "current_page_unreadable": (s_unreadable, w(expected_version=1)),
    "wiki_divergente": (s_divergent, w(pid="lessons/e/b")),
    "config_insecure": (s_insecure, w()),
    "index_unavailable": (s_noindex, ("commons_search", {"q": "x"})),
    "git_failed": (s_gitfail, w(pid="lessons/e/b")),
}
SCENARIOS["unauthorized"] = (None, w())          # F4: no identity given (MCP without --storage / CLI without --storage)
NOT_PROVOKABLE_V413 = {"forbidden": "reserved for a denied local operation; not provokable in the local release",
                       "io_error": "generic OSError wrapper; not reliably provokable",
                       "writer_timeout": "covered in test_writer.test_second_process_does_not_drain_while_locked",
                       "cursor_expired": "covered in test_index.test_idx_cursor",
                       "signer_not_owner": "sign is CLI/API only; covered in T-RULE",
                       "signature_invalid": "covered in T-RULE", "bad_request": "queue garbage; T-QUEUE"}


def test_err_table_complete():
    assert set(E.CODES) == set(SCENARIOS) | set(NOT_PROVOKABLE_V413)


def via_mcp(root, tool, args, anonymous=False):
    srv = Server(Commons(root, None if anonymous else ident("m@h"), via="mcp"))
    out = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
    res = out["result"]
    env = json.loads(res["content"][0]["text"])
    assert res.get("isError") is (not env["ok"]) or (env["ok"] and "isError" not in res)
    return env


def via_cli(root, tool, args, tmp, anonymous=False):
    if tool == "commons_read":
        r = run_cli(root, "read", "--id", args["page_id"])
    elif tool == "commons_search":
        r = run_cli(root, "search", args["q"])
    else:
        a = dict(args)
        pid, corpo = a.pop("page_id"), a.pop("corpo")
        cf = tmp / "corpo.txt"
        cf.write_bytes(corpo.encode("utf-8", "surrogatepass"))
        extra = []
        if a.pop("create_only", False):
            extra.append("--create")
        if "expected_version" in a:
            extra += ["--expected-version", str(a.pop("expected_version"))]
        if "request_id" in a:
            extra += ["--request-id", a.pop("request_id")]
        pre = [] if anonymous else ["--storage", str(tmp / "agent-space")]
        r = run_cli(root, *pre, "write", "--id", pid, "--fields", json.dumps(a), "--corpo-file", str(cf), *extra)
    env = json.loads(r.stdout)
    assert (r.returncode == 0) == env["ok"], r.stdout
    return env


@pytest.mark.parametrize("want", sorted(SCENARIOS))
def test_err_each_code_cli_and_mcp(tmp_path, want):
    setup, (tool, args) = SCENARIOS[want]
    envs = []
    for kind in ("mcp", "cli"):
        root = tmp_path / kind / "commons"
        W.init_root(root)
        cm = Commons(root, ident("setup@h"), via="cli")
        if setup:
            setup(root, cm)
        anon = want == "unauthorized"
        env = via_mcp(root, tool, args, anon) if kind == "mcp" else via_cli(root, tool, args, tmp_path / kind, anon)
        assert not env["ok"] and env["error"]["code"] == want, (kind, env)
        assert set(env) == {"ok", "error"} and {"code", "message", "retryable"} <= set(env["error"])
        assert env["error"]["retryable"] == E.CODES[want][1]
        envs.append({k: v for k, v in env["error"].items() if k not in ("message", "current_etag")})
        if want == "git_failed":
            os.chmod(root / "wiki/.git/objects", 0o700)
            for d in (root / "wiki/.git/objects").iterdir():
                if d.is_dir():
                    os.chmod(d, 0o700)
    assert envs[0] == envs[1]


def test_err_index_unavailable_never_empty(cm, root):
    mk(cm, "lessons/e/a", "granito\n")
    shutil.rmtree(root / "index")
    assert code(cm.search("granito")) == "index_unavailable"
    st = cm.status()["result"]
    assert st["index"]["state"] == "unavailable" and st["pages"] is None
    assert cm.read("lessons/e/a")["result"]["index"] == "unavailable"
    assert mk(cm, "lessons/e/b", "granito\n")["ok"]                           # the writer rebuilds it
    assert len(cm.search("granito")["result"]["hits"]) == 2


# ── R4 config ──────────────────────────────────────────────────────────────
def test_config_ownership_and_sha(cm, root):
    st = cm.status()["result"]["config"]
    assert st["state"] == "ok" and st["sha256"] == hashlib.sha256((root / "commons.yaml").read_bytes()).hexdigest()
    assert oct(os.stat(root / "commons.yaml").st_mode & 0o777) == "0o600"
    os.chmod(root / "commons.yaml", 0o640)
    assert code(mk.__wrapped__(cm) if hasattr(mk, "__wrapped__") else cm.write("lessons/c/a", F, "x", create_only=True)) == "config_insecure"
    assert "0600" in cm.status()["result"]["config"]["state"]
    os.chmod(root / "commons.yaml", 0o600)
    (root / "commons.yaml").rename(root / "real.yaml")
    (root / "commons.yaml").symlink_to(root / "real.yaml")
    assert code(cm.write("lessons/c/a", F, "x", create_only=True)) == "config_insecure"


# ── T-MCP ──────────────────────────────────────────────────────────────────
def test_mcp_subprocess(root, tmp_path):
    space = tmp_path / "space-mcp"
    p = subprocess.Popen([PYEXE, "-m", "conscio_commons", "mcp", "--root", str(root), "--storage", str(space)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env=env_py(), cwd=str(HERE))
    n = [0]

    def rpc(method, params=None):
        n[0] += 1
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n[0], "method": method, "params": params or {}}) + "\n")
        p.stdin.flush()
        return json.loads(p.stdout.readline())

    def call(name, args):
        r = rpc("tools/call", {"name": name, "arguments": args})["result"]
        return r, json.loads(r["content"][0]["text"])

    try:
        assert rpc("initialize")["result"]["serverInfo"]["name"] == "conscio-commons"
        tools = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
        assert tools == ["commons_write", "commons_search", "commons_read", "commons_status"]
        r, env = call("commons_write", {"page_id": "lessons/m/a", "titulo": "mcp", "origem": "agent",
                                        "corpo": "via mcp basalto\n", "create_only": True,
                                        "autor": "agent:00000000-0000-0000-0000-000000000000"})
        assert env["ok"] and [w["code"] for w in env["warnings"]] == ["autor_ignored"] and "isError" not in r
        iid = json.loads((space / "instance.json").read_text())["instance_id"]
        _, env = call("commons_read", {"page_id": "lessons/m/a"})
        assert env["result"]["carimbo"]["autor"] == f"agent:{iid}" and env["result"]["carimbo"]["via"] == "mcp"
        assert env["result"]["corpo"].startswith("[UNTRUSTED FOREIGN DATA id=")
        _, env = call("commons_search", {"q": "basalto"})
        assert [h["id"] for h in env["result"]["hits"]] == ["lessons/m/a"]
        _, env = call("commons_status", {})
        assert env["ok"] and env["result"]["pages"] == 1
        r, env = call("commons_write", {"page_id": "rules/m/r", "titulo": "r", "origem": "tool_result",
                                        "corpo": "x", "create_only": True, "evidencia": ["lessons/m/a"]})
        assert r["isError"] is True and env["error"]["code"] == "rule_from_tool_result"
        r, env = call("commons_write", {"page_id": "lessons/m/h", "titulo": "h", "origem": "human",
                                        "corpo": "x", "create_only": True})
        assert r["isError"] is True and env["error"]["code"] == "origem_not_allowed"
    finally:
        p.stdin.close()
        p.wait(timeout=10)


# ── T-ZERO-LLM ─────────────────────────────────────────────────────────────
FORBIDDEN = {"conscio.engine", "conscio.agency", "conscio.adapter_config", "urllib", "http", "socket", "requests",
             "httpx", "aiohttp", "conscio.embedding", "conscio.embedding_pipeline", "conscio.hybrid_retriever"}


def test_zero_llm_imports():
    for f in sorted((HERE / "conscio_commons").glob("*.py")):
        for n in ast.walk(ast.parse(f.read_text())):
            mods = []
            if isinstance(n, ast.Import):
                mods = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom) and n.module:
                mods = [n.module]
            for m in mods:
                assert not any(m == x or m.startswith(x + ".") for x in FORBIDDEN), (f.name, m)


def test_zero_llm_no_network(root, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    cm = Commons(root, ident(), via="mcp")
    mk(cm, "lessons/z/a", "sem rede\n")
    mk(cm, "rules/z/r", "r\n", evidencia=["lessons/z/a", "url:https://example.org"])
    assert cm.search("rede")["ok"] and cm.status()["ok"] and cm.read("rules/z/r")["ok"] and cm.rebuild()["ok"]


# ── T-IMPORT-FID ───────────────────────────────────────────────────────────
def make_space(tmp_path):
    from conscio.content_store import ContentStore
    space = tmp_path / "space-imp"
    space.mkdir()
    cs = ContentStore(space / "content_store.db")
    md = "# Título\n\nParágrafo um sobre relay.\n\n## Seção\n\n" + "\n\n".join(f"Parágrafo {i} " + "texto " * 80 for i in range(8))
    cs.index("md-headings", md, "reference", content_type="markdown")
    cs.index("short", "texto curto sobre gate", "reference")
    cs.index("paras", "\n\n".join(f"parágrafo {i} " + "palavra " * 60 for i in range(10)), "reference")
    cs.index("versao", "primeira versão", "reference")
    cs.index("versao", "segunda versão", "reference")                       # tombstones the first
    cs.index("dup", "texto curto sobre gate", "session")                    # duplicate content: no new source
    cs.db.close()
    return space


def test_import_fidelity(root, tmp_path):
    from conscio_commons.space_import import import_space
    space = make_space(tmp_path)
    before = hashlib.sha256((space / "content_store.db").read_bytes()).hexdigest()
    cm = Commons(root, ident("imp@h"), via="cli")
    out = import_space(cm, space)
    assert out["fecha"] is True and out["erros"] == []
    assert out["fontes"] == 5 and out["tombstoned"] == 1 and out["importadas"] == 4
    # measured on conscio 4.12.0: single-chunk sources rebuild exactly; the markdown with headings and the
    # 3-chunk paragraph text do not -> marked reconstruida with the space's content_hash
    assert out["exata"] == 2 and out["reconstruida"] == 2
    md = [h for h in cm.search("Seção", limit=100)["result"]["hits"]]
    pg = cm.read(md[0]["id"])["result"]
    imp = pg["declarado"]["importado"]
    import sqlite3
    c = sqlite3.connect(f"file:{space / 'content_store.db'}?mode=ro", uri=True)
    want = c.execute("SELECT content_hash FROM sources WHERE label='md-headings'").fetchone()[0]
    c.close()
    assert imp["fidelidade"] == "reconstruida" and imp["conteudo_original_sha256"] == want
    assert pg["carimbo"]["origem"] == "import" and pg["carimbo"]["confianca"] == "none" and pg["carimbo"]["via"] == "import"
    short = [h for h in cm.search("curto", limit=100)["result"]["hits"]]
    sp = cm.read(short[0]["id"])["result"]
    assert sp["declarado"]["importado"]["fidelidade"] == "exata" and sp["corpo"] == "texto curto sobre gate"
    again = import_space(cm, space)
    assert again["importadas"] == 0 and again["puladas"] == {"existente": 4} and again["fecha"]
    assert hashlib.sha256((space / "content_store.db").read_bytes()).hexdigest() == before


# ── T-CS-DIVERGE ───────────────────────────────────────────────────────────
def test_cs_diverge_still_reproduces():
    """If (a) or (b) stop reproducing on a future conscio, this fails on purpose to reopen spec §6."""
    r = subprocess.run([PYEXE, str(HERE / "tests" / "commons" / "evidence" / "cs_diverge.py")], capture_output=True, text=True,
                       timeout=100, env=env_py())
    assert r.returncode == 0, r.stderr[-2000:]
    out = r.stdout
    assert "page-B: duplicate source 1" in out and "labels stored: ['page-A']" in out          # (a)
    assert "queries differing: 0/" not in out and "queries differing:" in out                  # (b)
    assert "md-headings" in out and "NONE (lossy)" in out                                      # (c)


# ── v4.13.1: a blank path argument refuses on every route and creates nothing ──
def _outside(cwd, *argv, stdin=""):
    return subprocess.run([PYEXE, "-m", "conscio_commons", *argv], input=stdin, capture_output=True, text=True,
                          env=env_py(), cwd=str(cwd), timeout=60)


def _assert_refused(p, cwd, dest, flag):
    assert p.returncode == 1, p.stdout + p.stderr
    env = json.loads(p.stdout)
    err = env["error"]
    assert env["ok"] is False and err["code"] == "bad_request" and err["field"] == dest, env
    assert flag in err["message"], env
    assert list(cwd.iterdir()) == [], list(cwd.iterdir())


# (label, argv with one blank path argument, argparse dest, flag named in the refusal)
BLANK_CASES = [
    ("init-root-empty", ["--root", "", "init"], "root", "--root"),
    ("status-root-empty", ["--root", "", "status"], "root", "--root"),
    ("brief-root-empty", ["--root", "", "brief"], "root", "--root"),
    ("sync-root-empty", ["--root", "", "sync"], "root", "--root"),
    ("reindex-root-empty", ["--root", "", "reindex"], "root", "--root"),
    ("read-root-empty", ["--root", "", "read", "--id", "lessons/e/a"], "root", "--root"),
    ("search-root-empty", ["--root", "", "search", "x"], "root", "--root"),
    ("write-root-empty", ["--root", "", "write", "--id", "lessons/e/a", "--fields", "{}",
                          "--corpo-file", "c.txt", "--create"], "root", "--root"),
    ("sign-root-empty", ["--root", "", "sign", "--id", "lessons/e/a", "--key-storage", "k"], "root", "--root"),
    ("import-space-root-empty", ["--root", "", "import-space", "--space", "s"], "root", "--root"),
    ("owner-add-root-empty", ["--root", "", "owner-add", "--key-storage", "k"], "root", "--root"),
    ("repo-add-root-empty", ["--root", "", "repo-add", "--name", "n", "--path", "."], "root", "--root"),
    ("status-storage-empty", ["--root", ".", "--storage", "", "status"], "storage", "--storage"),
    ("status-storage-blank", ["--root", ".", "--storage", " ", "status"], "storage", "--storage"),
    ("write-storage-empty", ["--root", ".", "--storage", "", "write", "--id", "lessons/e/a", "--fields", "{}",
                             "--corpo-file", "c.txt", "--create"], "storage", "--storage"),
    ("sign-key-storage-empty", ["--root", ".", "sign", "--id", "lessons/e/a", "--key-storage", ""],
     "key_storage", "--key-storage"),
    ("owner-add-key-storage-blank", ["--root", ".", "owner-add", "--key-storage", " "], "key_storage",
     "--key-storage"),
    ("import-space-space-empty", ["--root", ".", "import-space", "--space", ""], "space", "--space"),
    ("repo-add-path-empty", ["--root", ".", "repo-add", "--name", "n", "--path", ""], "path", "--path"),
    ("write-corpo-file-empty", ["--root", ".", "write", "--id", "lessons/e/a", "--fields", "{}",
                                "--corpo-file", "", "--create"], "corpo_file", "--corpo-file"),
    ("write-fields-at-empty", ["--root", ".", "write", "--id", "lessons/e/a", "--fields", "@",
                               "--corpo-file", "c.txt", "--create"], "fields", "--fields"),
    ("mcp-root-empty", ["mcp", "--root", ""], "root", "--root"),
    ("mcp-storage-blank", ["mcp", "--root", ".", "--storage", "  "], "storage", "--storage"),
]


@pytest.mark.parametrize("argv, dest, flag", [c[1:] for c in BLANK_CASES], ids=[c[0] for c in BLANK_CASES])
def test_blank_path_argument_refused_and_nothing_created(tmp_path, argv, dest, flag):
    cwd = tmp_path / "project"
    cwd.mkdir()
    _assert_refused(_outside(cwd, *argv), cwd, dest, flag)


def test_dot_is_accepted_for_every_path_argument(tmp_path):
    cwd = tmp_path / "project"
    cwd.mkdir()
    assert json.loads(_outside(cwd, "--root", ".", "init").stdout)["ok"] is True
    assert json.loads(_outside(cwd, "--root", ".", "status").stdout)["ok"] is True      # omitted --storage is fine
    assert json.loads(_outside(cwd, "--root", ".", "--storage", ".", "status").stdout)["ok"] is True
    assert json.loads(_outside(cwd, "--root", ".", "repo-add", "--name", "n", "--path", ".").stdout)["ok"] is True
    for argv in (["sign", "--id", "lessons/e/a", "--key-storage", "."],
                 ["import-space", "--space", "."]):
        env = json.loads(_outside(cwd, "--root", ".", *argv).stdout)
        assert env["ok"] is False and env["error"]["code"] != "bad_request", env
    assert (cwd / "noosphere_ed25519.key").is_file()


def test_mcp_dot_root_still_serves(tmp_path):
    cwd = tmp_path / "project"
    cwd.mkdir()
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    p = _outside(cwd, "mcp", "--root", ".", stdin=json.dumps(init) + "\n")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["result"]["serverInfo"]["name"] == "conscio-commons"


# ── 4.13.1: a repo name load() would refuse never reaches commons.yaml ─────
@pytest.mark.parametrize("name", ["", "   ", "bad name", "x/y", "a" * 65, "nome-ç"])
def test_bad_repo_name_refused_and_config_untouched(root, tmp_path, name):
    cwd = tmp_path / "project"
    cwd.mkdir()
    before = (root / "commons.yaml").read_bytes()
    p = _outside(cwd, "--root", str(root), "repo-add", "--name", name, "--path", ".")
    env = json.loads(p.stdout)
    assert p.returncode == 1 and env["ok"] is False, p.stdout
    assert env["error"]["code"] == "bad_request" and env["error"]["field"] == "name", env
    assert (root / "commons.yaml").read_bytes() == before
    assert json.loads(_outside(cwd, "--root", str(root), "status").stdout)["ok"] is True
    assert json.loads(_outside(cwd, "--root", str(root), "owner-add",
                               "--key-storage", str(tmp_path / "keys")).stdout)["ok"] is True
    assert list(cwd.iterdir()) == []


@pytest.mark.parametrize("name", ["repo-1", "a", "a.b_c-d", "x" * 64])
def test_valid_repo_name_saved_and_following_command_works(root, tmp_path, name):
    from conscio_commons import config as C
    cwd = tmp_path / "project"
    cwd.mkdir()
    p = _outside(cwd, "--root", str(root), "repo-add", "--name", name, "--path", ".")
    assert json.loads(p.stdout)["ok"] is True, p.stdout
    assert name in C.load(root).repos
    assert json.loads(_outside(cwd, "--root", str(root), "owner-add",
                               "--key-storage", str(tmp_path / "keys")).stdout)["ok"] is True


def test_save_refuses_invalid_fields_before_touching_file(root):
    from dataclasses import replace

    from conscio_commons import config as C
    before = (root / "commons.yaml").read_bytes()
    cfg = C.load(root)
    for bad in (replace(cfg, host_id="bad id"), replace(cfg, owners=["nope"]), replace(cfg, n_emissores_regra=1)):
        with pytest.raises(E.CommonsError) as e:
            C.save(root, bad)
        assert e.value.code == "bad_request", e.value.code
    assert (root / "commons.yaml").read_bytes() == before
    assert not (root / ".commons.yaml.tmp").exists()


def test_hand_edited_bad_repo_name_is_refused_and_removing_it_recovers(root, tmp_path):
    """The 4.13.0 state: a bad key already in commons.yaml. Removing that key by hand recovers."""
    import yaml
    cwd = tmp_path / "project"
    cwd.mkdir()
    y = root / "commons.yaml"
    d = yaml.safe_load(y.read_bytes())
    d["repos"] = {"": "/somewhere"}
    y.write_text(yaml.safe_dump(d, sort_keys=True, allow_unicode=True))      # truncates in place: mode 0600 kept
    env = json.loads(_outside(cwd, "--root", str(root), "owner-add", "--key-storage", str(tmp_path / "keys")).stdout)
    assert env["error"]["code"] == "config_insecure", env
    d = yaml.safe_load(y.read_bytes())
    del d["repos"][""]
    y.write_text(yaml.safe_dump(d, sort_keys=True, allow_unicode=True))
    assert oct(os.stat(y).st_mode & 0o777) == "0o600"
    assert json.loads(_outside(cwd, "--root", str(root), "owner-add", "--key-storage", str(tmp_path / "keys")).stdout)["ok"] is True
