"""T-FMT, T-VAL, T-STAMP."""
import hashlib
import os
import pathlib

import pytest
import yaml
from conftest import code, ident, mk, sync

from conscio_commons import page as P
from conscio_commons.api import Commons

# 27 strings that plain YAML would re-type or mangle
RETYPE = ["yes", "no", "on", "off", "true", "False", "null", "~", "0x1F", "0o17", "1e3", "1_000", ".inf",
          "-.Inf", ".NaN", "2026-12-30", "12:30:00", "2026-12-30T10:00:00Z", "+1", "007", "3.14", "-0",
          "'aspas'", '"duplas"', "#comentario", "chave: valor", "!!python/object:os.system"]
# 7 hostile bodies
BODIES = ["---\nfalso: frontmatter\n---\n", "\n---\n", "linha\r\ncrlf\r\n", "\ufeffBOM no corpo\n",
          "sep\u2028linha\x85nel\n", "emoji 🙂 e \U0010fffd\n", ""]
CARIMBO = {"autor": "agent:6d0e7726-9cb9-4cd6-af4f-7417b5da88f1", "autor_rotulo": "x@y: z", "via": "mcp",
           "origem": "agent", "confianca": "asserted", "versao": 3, "criado": "2026-12-30T23:41:00.000000Z",
           "atualizado": "2026-12-31T09:20:00.000000Z", "escrita": "k-0179", "conteudo_sha256": "0" * 64}


def decl(pid, titulo="t", **kw):
    d = {"commons": 1, "id": pid, "tipo": P.tipo_of(pid), "titulo": titulo, "origem": "agent"}
    d.update(kw)
    return P.validate_declarado(pid, d)


# ── T-FMT ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("s", RETYPE + ["  espaço nas bordas ", "tab\there", "nel\x85x", "ls\u2028x",
                                        "\\barra", "{a: 1}", "[a, b]", "- item", "& *alias", "%TAG"])
def test_fmt_titles_roundtrip(s):
    d = decl("lessons/x/a", titulo=s, tags=["a:b", "v4.13"], evidencia=["url:https://x.org/a?b=c#d"])
    raw = P.serialize(d, "corpo\n", CARIMBO)
    pg = P.parse(raw, expect_id="lessons/x/a")
    assert pg.declarado == d and pg.declarado["titulo"] == s and pg.carimbo == CARIMBO
    assert P.serialize(pg.declarado, pg.corpo, pg.carimbo) == raw            # byte-stable
    fm, _ = P.split(raw)
    plain = yaml.safe_load(fm)                                                  # stock safe_load reads it
    assert plain["titulo"] == s and isinstance(plain["titulo"], str)


def test_fmt_retype_count():
    assert len(RETYPE) == 27 and len(BODIES) == 7


@pytest.mark.parametrize("body", BODIES)
def test_fmt_bodies_byte_exact(body):
    d = decl("lessons/x/b")
    raw = P.serialize(d, body, CARIMBO)
    pg = P.parse(raw)
    assert pg.corpo == body
    assert P.serialize(pg.declarado, pg.corpo, pg.carimbo) == raw


def test_fmt_bom_rules():
    raw = P.serialize(decl("lessons/x/c"), "\ufeffcorpo\n", CARIMBO)
    assert P.parse(raw).corpo.startswith("\ufeff")
    with pytest.raises(P.CommonsError) as e:
        P.parse(b"\xef\xbb\xbf" + raw)
    assert e.value.code == "bad_format"


def test_fmt_canonical_form_pinned():
    """R2: canonical form = prefix + declared lines + '---\\n' + body; carimbo is outside it."""
    d = decl("lessons/x/d", titulo='a "b"', tags=["t"])
    want = (b'commons-canon-1\ncommons: 1\nid: "lessons/x/d"\ntipo: "lesson"\ntitulo: "a \\"b\\""\n'
            b'origem: "agent"\nevidencia: []\ntags: ["t"]\nsubstitui: []\n---\ncorpo\n')
    assert P.canonical_bytes(d, "corpo\n") == want
    assert P.conteudo_sha256(d, "corpo\n") == hashlib.sha256(want).hexdigest()
    c2 = dict(CARIMBO, confianca="measured")
    assert P.parse(P.serialize(d, "corpo\n", c2)).conteudo_sha256() == P.conteudo_sha256(d, "corpo\n")


def test_fmt_python_tags_never_load():
    raw = b'---\ncommons: 1\nid: !!python/object/apply:os.system ["true"]\n---\nx\n'
    with pytest.raises(P.CommonsError) as e:
        P.parse(raw)
    assert e.value.code == "bad_yaml"


def test_fmt_duplicate_keys_refused():
    raw = b'---\ncommons: 1\nid: "lessons/x/a"\nid: "lessons/x/b"\n---\n'
    with pytest.raises(P.CommonsError) as e:
        P.parse(raw)
    assert e.value.code == "bad_yaml"


# ── T-VAL ──────────────────────────────────────────────────────────────────
BAD_IDS = ["", "lessons", "lessons/", "/lessons/a", "lessons/../rules/a", "lessons/./a", "lessons/A",
           "lessons/a.md", "lessons/.a", "lessons/a/", "outros/a", "lessons/a b", "lessons/" + "a" * 81,
           "lessons/" + "/".join(["a"] * 7), "lessons\\a", "lessons/a\x00", "lessons/é", "lessons/-a"]


@pytest.mark.parametrize("pid", BAD_IDS)
def test_val_bad_ids(cm, pid):
    assert code(cm.write(pid, {"titulo": "t", "origem": "agent"}, "x", create_only=True)) == "bad_id"


@pytest.mark.parametrize("fields,want,field", [
    ({"titulo": "t", "origem": "robo"}, "bad_origem", "origem"),
    ({"titulo": "t", "origem": "import"}, "origem_not_allowed", "origem"),
    ({"titulo": "t", "origem": "hook"}, "origem_not_allowed", "origem"),
    ({"titulo": "t", "origem": "agent", "confianca_teto": "alta"}, "bad_confianca", "confianca_teto"),
    ({"titulo": "t", "origem": "agent", "confianca": "measured"}, "bad_field", "confianca"),
    ({"titulo": "t", "origem": "agent", "novo": 1}, "bad_field", "novo"),
    ({"titulo": "", "origem": "agent"}, "bad_field", "titulo"),
    ({"titulo": "a\nb", "origem": "agent"}, "bad_field", "titulo"),
    ({"titulo": "t" * 201, "origem": "agent"}, "bad_field", "titulo"),
    ({"titulo": "t", "origem": "agent", "tipo": "rule"}, "tipo_mismatch", "tipo"),
    ({"titulo": "t", "origem": "agent", "id": "lessons/v/outro"}, "id_mismatch", "id"),
    ({"titulo": "t", "origem": "agent", "commons": 2}, "commons_unsupported", "commons"),
    ({"titulo": "t", "origem": "agent", "tags": ["com espaço"]}, "bad_field", "tags"),
    ({"titulo": "t", "origem": "agent", "evidencia": ["ftp://x"]}, "bad_field", "evidencia"),
    ({"titulo": "t", "origem": "agent", "substitui": [f"lessons/v/s{i}" for i in range(17)]}, "too_large", "substitui"),
    ({"titulo": "t", "origem": "agent", "evidencia": [f"url:https://x.org/{'a' * 260}{i}" for i in range(64)]},
     "too_large", "frontmatter"),
    ({"titulo": "t", "origem": "agent", "importado": {"espaco": "x", "fonte": "1", "fidelidade": "exata"}},
     "bad_field", "importado"),
])
def test_val_fields(cm, fields, want, field):
    e = cm.write("lessons/v/a", fields, "x\n", create_only=True)
    assert code(e) == want and e["error"].get("field") == field, e


def test_val_body(cm):
    assert code(cm.write("lessons/v/a", {"titulo": "t", "origem": "agent"}, "a\x00b", create_only=True)) == "bad_body"
    big = "x" * (256 * 1024 + 1)
    assert code(cm.write("lessons/v/a", {"titulo": "t", "origem": "agent"}, big, create_only=True)) == "too_large"
    assert cm.write("lessons/v/a", {"titulo": "t", "origem": "agent"}, "x" * (256 * 1024), create_only=True)["ok"]


def _tree_state(p):
    out = {}
    for dp, dn, fn in os.walk(p):
        for f in fn:
            q = os.path.join(dp, f)
            out[q] = (pathlib.Path(q).read_bytes(), os.stat(q).st_mtime_ns)
    return out


@pytest.mark.parametrize("where", ["dir_out", "dir_in", "file_out", "file_in"])
def test_val_symlinks(cm, root, tmp_path, where):
    outside = tmp_path / "fora"
    outside.mkdir()
    (outside / "x.md").write_text("alvo fora\n")
    mk(cm, "lessons/ok/a", "página válida\n")
    mk(cm, "decisions/real/x", "decisão real\n")
    wiki = root / "wiki"
    if where == "dir_out":
        os.rename(wiki / "decisions", tmp_path / "decisions-orig")
        os.symlink(outside, wiki / "decisions")
        pid = "decisions/x"
    elif where == "dir_in":
        (wiki / "decisions" / "alias").symlink_to(wiki / "decisions" / "real")
        pid = "decisions/alias/x"
    elif where == "file_out":
        (wiki / "decisions" / "x.md").symlink_to(outside / "x.md")
        pid = "decisions/x"
    else:
        (wiki / "decisions" / "x.md").symlink_to(wiki / "decisions" / "real" / "x.md")
        pid = "decisions/x"
    before = _tree_state(outside) | _tree_state(wiki / "decisions" / "real") if (wiki / "decisions" / "real").exists() and where != "dir_out" else _tree_state(outside)
    assert code(cm.read(pid)) == "symlink_refused"
    assert code(cm.write(pid, {"titulo": "t", "origem": "agent"}, "pwn\n", create_only=True)) == "symlink_refused"
    assert code(cm.write(pid, {"titulo": "t", "origem": "agent"}, "pwn\n", expected_version=1)) == "symlink_refused"
    sync(root)
    st = cm.status()["result"]
    assert any(p["code"] == "symlink_refused" for p in st["paginas_invalidas"]), st
    assert cm.read("lessons/ok/a")["ok"]
    after = _tree_state(outside) | _tree_state(wiki / "decisions" / "real") if (wiki / "decisions" / "real").exists() and where != "dir_out" else _tree_state(outside)
    assert before == after                                                       # target never touched


def test_val_wiki_itself_symlinked(cm, root, tmp_path):
    mk(cm, "lessons/a/b")
    os.rename(root / "wiki", tmp_path / "wiki-real")
    os.symlink(tmp_path / "wiki-real", root / "wiki")
    assert code(cm.read("lessons/a/b")) == "symlink_refused"


# ── T-STAMP ────────────────────────────────────────────────────────────────
def test_stamp_forgeries_never_reach_carimbo(cm):
    r = cm.write("lessons/s/a", {"titulo": "t", "origem": "agent", "autor": "agent:00000000-0000-0000-0000-000000000000",
                                 "autor_rotulo": "root@evil"}, "x\n", create_only=True)
    assert r["ok"] and [w["code"] for w in r["warnings"]] == ["autor_ignored"]
    c = cm.read("lessons/s/a")["result"]["carimbo"]
    assert c["autor"] == cm.identity.autor and c["autor_rotulo"] == cm.identity.rotulo
    assert P.AGENT_RE.match(c["autor"]) and c["autor"] != c["autor_rotulo"]
    assert c["versao"] == 1 and c["via"] == "mcp" and c["escrita"].startswith("k-")
    for k, v in [("versao", 99), ("criado", "2000-01-01T00:00:00.000000Z"), ("escrita", "x"), ("via", "cli"),
                 ("confianca", "measured"), ("carimbo", {"autor": "x"}), ("conteudo_sha256", "0" * 64)]:
        e = cm.write("lessons/s/b", {"titulo": "t", "origem": "agent", k: v}, "x\n", create_only=True)
        assert code(e) == "bad_field", (k, e)
    assert cm.read("lessons/s/b")["error"]["code"] == "not_found"


def test_stamp_human_only_from_cli(root):
    mcp = Commons(root, ident(), via="mcp")
    assert code(mcp.write("lessons/h/a", {"titulo": "t", "origem": "human"}, "x\n", create_only=True)) == "origem_not_allowed"
    mcp_h = Commons(root, ident(), via="mcp", human=True)
    assert code(mcp_h.write("lessons/h/a", {"titulo": "t", "origem": "agent"}, "x\n", create_only=True)) == "origem_not_allowed"
    cli = Commons(root, ident(), via="cli")
    assert code(cli.write("lessons/h/a", {"titulo": "t", "origem": "human"}, "x\n", create_only=True)) == "origem_not_allowed"
    cli_h = Commons(root, ident(), via="cli", human=True)
    assert cli_h.write("lessons/h/a", {"titulo": "t", "origem": "agent"}, "x\n", create_only=True)["ok"]
    assert cli_h.read("lessons/h/a")["result"]["carimbo"]["origem"] == "human"


def test_stamp_criado_preserved(cm):
    mk(cm, "lessons/s/c")
    c1 = cm.read("lessons/s/c")["result"]["carimbo"]
    assert cm.write("lessons/s/c", {"titulo": "t2", "origem": "agent"}, "y\n", expected_version=1)["ok"]
    c2 = cm.read("lessons/s/c")["result"]["carimbo"]
    assert c2["criado"] == c1["criado"] and c2["versao"] == 2 and c2["atualizado"] >= c1["atualizado"]
