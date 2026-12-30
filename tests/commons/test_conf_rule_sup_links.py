"""T-CONF, T-RULE, T-SUPERSEDE, T-LINKS."""
import subprocess
from pathlib import Path

from conftest import code, ident, mk, run_cli, sync, upd

from conscio_commons import config as C
from conscio_commons.api import Commons


def gitrepo(tmp_path) -> tuple[Path, str]:
    repo = tmp_path / "conscio-repo"
    repo.mkdir()
    env = {"GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    for c in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", *c], cwd=repo, env=env, check=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, env=env, capture_output=True, text=True).stdout.strip()
    return repo, sha


def add_repo(root, name, path):
    cfg = C.load(root)
    cfg.repos[name] = str(path)
    C.save(root, cfg)


def conf(cm, pid):
    return cm.read(pid)["result"]["carimbo"]["confianca"]


def wcodes(r):
    return [w["code"] for w in r["warnings"]]


# ── T-CONF [B1] ────────────────────────────────────────────────────────────
def test_conf_table(cm, root, tmp_path):
    repo, sha = gitrepo(tmp_path)
    add_repo(root, "conscio", repo)
    assert mk(cm, "lessons/c/base")["result"]["confianca"] == "asserted"              # nothing -> asserted
    r = mk(cm, "lessons/c/url", evidencia=["url:https://example.org/x"])
    assert r["result"]["confianca"] == "asserted" and wcodes(r) == ["ref_nao_verificavel"]
    r = mk(cm, "lessons/c/page", evidencia=["lessons/c/base"])
    assert r["result"]["confianca"] == "derived" and wcodes(r) == []
    r = mk(cm, "lessons/c/git", evidencia=[f"git:conscio@{sha}"])
    assert r["result"]["confianca"] == "measured" and wcodes(r) == []
    r = mk(cm, "lessons/c/gitbad", evidencia=["git:conscio@" + "0" * 40])
    assert r["result"]["confianca"] == "asserted" and wcodes(r) == ["ref_nao_verificavel"]
    r = mk(cm, "lessons/c/gitunlisted", evidencia=[f"git:outro@{sha}"])
    assert r["result"]["confianca"] == "asserted" and wcodes(r) == ["ref_nao_verificavel"]
    r = mk(cm, "lessons/c/frommeasured", evidencia=["lessons/c/git"])
    assert r["result"]["confianca"] == "measured"
    r = mk(cm, "lessons/c/fromderived", evidencia=["lessons/c/page"])
    assert r["result"]["confianca"] == "derived"
    r = mk(cm, "lessons/c/missing", evidencia=["lessons/c/nao-existe"])
    assert r["result"]["confianca"] == "asserted" and wcodes(r) == ["ref_nao_verificavel"]
    # teto only lowers
    assert mk(cm, "lessons/c/teto", evidencia=[f"git:conscio@{sha}"], confianca_teto="derived")["result"]["confianca"] == "derived"
    assert mk(cm, "lessons/c/teto2", confianca_teto="measured")["result"]["confianca"] == "asserted"
    assert mk(cm, "lessons/c/teto3", evidencia=["lessons/c/page"], confianca_teto="none")["result"]["confianca"] == "none"


def test_conf_edited_or_superseded_ref_does_not_count(cm, root):
    mk(cm, "lessons/c/a")
    mk(cm, "lessons/c/b")
    f = root / "wiki" / "lessons" / "c" / "a.md"
    f.write_bytes(f.read_bytes().replace(b"corpo\n", b"corpo editado a mao\n"))
    sync(root)
    r = mk(cm, "lessons/c/x", evidencia=["lessons/c/a"])
    assert r["result"]["confianca"] == "asserted" and wcodes(r) == ["ref_nao_verificavel"]
    mk(cm, "lessons/c/b2", substitui=["lessons/c/b"])
    r = mk(cm, "lessons/c/y", evidencia=["lessons/c/b"])
    assert r["result"]["confianca"] == "asserted" and wcodes(r) == ["ref_nao_verificavel"]
    st = cm.status()["result"]
    assert "lessons/c/a" in st["editadas_fora"]


def test_conf_import_is_none(cm):
    r = cm.write("lessons/import/x/a-1", {"titulo": "t", "origem": "tool_result",
                                          "importado": {"espaco": "s", "fonte": "1", "fidelidade": "exata"}},
                 "x\n", create_only=True, _via="import")
    assert r["ok"] and r["result"]["confianca"] == "none"
    assert cm.read("lessons/import/x/a-1")["result"]["carimbo"]["origem"] == "import"


def test_conf_degraded_flag(cm, root):
    mk(cm, "lessons/d/a")
    mk(cm, "lessons/d/b", evidencia=["lessons/d/a"])
    mk(cm, "lessons/d/a2", substitui=["lessons/d/a"])
    assert "lessons/d/b" in cm.status()["result"]["evidencia_degradada"]
    assert conf(cm, "lessons/d/b") == "derived"            # snapshot at write time, not rewritten


# ── T-RULE [B2] ────────────────────────────────────────────────────────────
def owner_key(root, tmp_path):
    ks = tmp_path / "owner-space"
    r = run_cli(root, "owner-add", "--key-storage", str(ks))
    assert r.returncode == 0, r.stdout + r.stderr
    from conscio.noosphere.keys import load_or_create_key
    return load_or_create_key(ks)


def test_rule_accident_protection(root, tmp_path):
    """v4.13 protects against ACCIDENT, not ADVERSARY (spec §2.4 [B2]): any process of the same OS
    user can run `--human`, read the owner's key if it lives under that user, or edit files. This test
    only proves a rule cannot become permanent by mistake."""
    a, b = Commons(root, ident("a@h"), via="mcp"), Commons(root, ident("b@h"), via="mcp")
    hook_like = Commons(root, ident("t@h"), via="mcp")
    mk(a, "lessons/r/la", "lição a\n")
    mk(b, "lessons/r/lb", "lição b\n")
    mk(hook_like, "lessons/r/lt", "lição de tool\n", origem="tool_result")
    assert code(a.write("rules/r/x", {"titulo": "t", "origem": "tool_result", "evidencia": ["lessons/r/la"]},
                        "r\n", create_only=True)) == "rule_from_tool_result"
    assert code(a.write("rules/r/x", {"titulo": "t", "origem": "agent"}, "r\n", create_only=True)) == "needs_evidence"
    r = mk(a, "rules/r/one", "regra\n", evidencia=["lessons/r/la"])
    w = next(x for x in r["warnings"] if x["code"] == "regra_proposta")
    assert w["faltando"] == ["emissores", "assinatura"]
    # only tool_result emitters besides one: lt (tool) + la -> 2 emitters, one non-tool: ok on emitters
    r = mk(a, "rules/r/two", "regra dois\n", evidencia=["lessons/r/la", "lessons/r/lb"])
    assert next(x for x in r["warnings"] if x["code"] == "regra_proposta")["faltando"] == ["assinatura"]
    # both emitters from tool_result -> not enough
    mk(Commons(root, ident("t2@h"), via="mcp"), "lessons/r/lt2", "x\n", origem="tool_result")
    r = mk(a, "rules/r/tools", "regra\n", evidencia=["lessons/r/lt", "lessons/r/lt2"])
    assert "emissores" in next(x for x in r["warnings"] if x["code"] == "regra_proposta")["faltando"]
    # non-owner signature
    from conscio.noosphere.keys import load_or_create_key
    (tmp_path / "stranger").mkdir()
    stranger = load_or_create_key(tmp_path / "stranger")
    key = owner_key(root, tmp_path)
    assert code(a.sign("rules/r/two", stranger)) == "signer_not_owner"
    # owner signature -> permanente, in the brief
    s = a.sign("rules/r/two", key)
    assert s["ok"], s
    assert a.read("rules/r/two")["result"]["estado_regra"] == "permanente"
    assert a.brief()["result"]["regras"] == ["rules/r/two"]
    # signing does not change the declared content; a content change sends it back to proposta
    r = upd(a, "rules/r/two", "regra dois, mudada\n")
    assert r["ok"] and a.read("rules/r/two")["result"]["estado_regra"] == "proposta"
    assert a.read("rules/r/two")["result"]["assinatura"] is None
    assert a.brief()["result"]["regras"] == []
    # re-sign, then an edit by hand also sends it back
    assert a.sign("rules/r/two", key)["ok"]
    assert a.brief()["result"]["regras"] == ["rules/r/two"]
    f = root / "wiki" / "rules" / "r" / "two.md"
    f.write_bytes(f.read_bytes().replace(b"mudada", b"MUDADA"))
    sync(root)
    assert a.read("rules/r/two")["result"]["estado_regra"] == "proposta"
    assert a.brief()["result"]["regras"] == []
    assert code(a.sign("rules/r/two", key)) == "current_page_unreadable"


def test_rule_edited_evidence_does_not_count(root, tmp_path):
    a, b = Commons(root, ident("a@h"), via="mcp"), Commons(root, ident("b@h"), via="mcp")
    mk(a, "lessons/e/la")
    mk(b, "lessons/e/lb")
    mk(a, "rules/e/r", "regra\n", evidencia=["lessons/e/la", "lessons/e/lb"])
    key = owner_key(root, tmp_path)
    assert a.sign("rules/e/r", key)["ok"]
    assert a.brief()["result"]["regras"] == ["rules/e/r"]
    f = root / "wiki" / "lessons" / "e" / "lb.md"
    f.write_bytes(f.read_bytes().replace(b'via: "mcp"', b'via: "cli"'))     # stamp-only hand edit (R1)
    sync(root)
    st = a.status()["result"]
    assert "lessons/e/lb" in st["editadas_fora"]
    assert {"id": "rules/e/r", "faltando": ["emissores"]} in st["regras_propostas"]
    assert a.brief()["result"]["regras"] == []


def test_rule_bad_signature(root, tmp_path, cm):
    b = Commons(root, ident("b@h"), via="mcp")
    mk(cm, "lessons/s/a")
    mk(b, "lessons/s/b")
    mk(cm, "rules/s/r", "regra\n", evidencia=["lessons/s/a", "lessons/s/b"])
    key = owner_key(root, tmp_path)
    import base64

    from conscio.noosphere.keys import public_key_bytes
    etag = cm.read("rules/s/r")["result"]["etag"]
    req = {"kind": "sign", "page_id": "rules/s/r", "chave": "ed25519:" + public_key_bytes(key).hex(),
           "sig": base64.b64encode(b"\x00" * 64).decode(), "sobre": etag, "via": "cli"}
    assert code(cm._submit(req)) == "signature_invalid"


# ── T-SUPERSEDE ────────────────────────────────────────────────────────────
def test_supersede(cm, root, tmp_path):
    mk(cm, "lessons/u/old", "texto antigo gitea\n")
    mk(cm, "decisions/u/d", "decisão gitea\n")
    w = {"titulo": "t", "origem": "agent"}
    assert code(cm.write("lessons/u/n", dict(w, substitui=["lessons/u/nada"]), "x", create_only=True)) == "supersede_target_missing"
    assert code(cm.write("lessons/u/n", dict(w, substitui=["decisions/u/d"]), "x", create_only=True)) == "supersede_cross_type"
    assert code(cm.write("lessons/u/n", dict(w, substitui=["lessons/u/n"]), "x", create_only=True)) == "supersede_cycle"
    assert code(cm.write("lessons/u/n", dict(w, substitui=[f"lessons/u/x{i}" for i in range(17)]), "x",
                         create_only=True)) == "too_large"
    mk(cm, "lessons/u/new", "texto novo gitea\n", substitui=["lessons/u/old"])
    assert code(upd(cm, "lessons/u/old", "x\n", substitui=["lessons/u/new"])) == "supersede_cycle"
    hits = [h["id"] for h in cm.search("gitea")["result"]["hits"]]
    assert "lessons/u/old" not in hits and "lessons/u/new" in hits
    hits = cm.search("gitea", incluir_substituidas=True)["result"]["hits"]
    old = next(h for h in hits if h["id"] == "lessons/u/old")
    assert old["substituida_por"] == ["lessons/u/new"]
    assert cm.read("lessons/u/old")["result"]["substituida_por"] == ["lessons/u/new"]
    mk(cm, "lessons/u/new2", "outro\n", substitui=["lessons/u/old"])
    assert {"alvo": "lessons/u/old", "por": ["lessons/u/new", "lessons/u/new2"]} in cm.status()["result"]["conflitos"]
    # the brief never resurrects a superseded rule
    b = Commons(root, ident("b@h"), via="mcp")
    mk(b, "lessons/u/lb")
    key = owner_key(root, tmp_path)
    mk(cm, "rules/u/r1", "regra 1\n", evidencia=["lessons/u/new", "lessons/u/lb"])
    assert cm.sign("rules/u/r1", key)["ok"]
    assert cm.brief()["result"]["regras"] == ["rules/u/r1"]
    mk(cm, "rules/u/r2", "regra 2\n", evidencia=["lessons/u/new", "lessons/u/lb"], substitui=["rules/u/r1"])
    assert cm.brief()["result"]["regras"] == []
    assert cm.sign("rules/u/r2", key)["ok"]
    assert cm.brief()["result"]["regras"] == ["rules/u/r2"]


# ── T-LINKS ────────────────────────────────────────────────────────────────
def test_links(cm, root):
    mk(cm, "lessons/l/a")
    corpo = ("ver [[lessons/l/a]] e [[lessons/l/a|texto]] e [[lessons/l/quebrado]]\n"
             "```\n[[lessons/l/em-codigo]]\n```\n`[[lessons/l/inline]]`\n[[Nao E Id]]\n")
    mk(cm, "lessons/l/b", corpo, evidencia=["lessons/l/a", "lessons/l/ev-quebrada"])
    d = cm.read("lessons/l/b")["result"]["derivados"]["links"]
    assert d == [{"para": "lessons/l/a", "tipo": "corpo"}, {"para": "lessons/l/quebrado", "tipo": "corpo"},
                 {"para": "lessons/l/a", "tipo": "evidencia"}, {"para": "lessons/l/ev-quebrada", "tipo": "evidencia"}]
    st = cm.status()["result"]["links_quebrados"]
    assert st == [{"de": "lessons/l/b", "para": "lessons/l/ev-quebrada"}, {"de": "lessons/l/b", "para": "lessons/l/quebrado"}]
    from conscio_commons.index import Index
    def table():
        ix = Index(root, readonly=True)
        try:
            return sorted(tuple(r) for r in ix.db.execute("SELECT de, para, tipo FROM links"))
        finally:
            ix.close()
    inc = table()
    assert Commons(root, ident()).rebuild()["ok"]
    assert table() == inc
