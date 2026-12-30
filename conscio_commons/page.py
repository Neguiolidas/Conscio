"""Commons page format `commons: 1`: markdown + YAML frontmatter. Spec §2.

    ---
    <declared fields, fixed order>      written by the client, validated for format only
    carimbo: {...}                      written by the writer only
    assinatura: {...}                   rules only, from a `sign` request
    ---
    <body, stored byte for byte>

Serialization is ours, not yaml.dump: fixed key order, every string double-quoted
with a fixed escape set, lists and blocks in flow style. The result is plain YAML
(yaml.safe_load reads it) and byte-stable: serialize(parse(serialize(p))) == serialize(p).

Canonical form (R2), what conteudo_sha256 and the owner's signature cover:
    b"commons-canon-1\\n" + <the declared lines exactly as serialized here> + b"---\\n" + <body bytes>
Only the declared fields and the body. The carimbo is protected separately by the
writer's ledger (sha of the whole file it wrote, R1).
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field

import yaml

from .errors import CommonsError

FORMAT = 1
TIPOS = {"decision": "decisions", "rule": "rules", "lesson": "lessons", "session": "sessions"}
FOLDER_TO_TIPO = {v: k for k, v in TIPOS.items()}
ORIGENS_DECLARADAS = ("human", "agent", "tool_result", "relay")
ORIGENS_CARIMBO = ("human", "agent", "tool_result", "relay", "import")
CONFIANCAS = ("measured", "derived", "asserted", "none")          # strongest first
VIAS = ("mcp", "cli", "import", "hook", "relay")
FIDELIDADES = ("exata", "reconstruida")

DECLARED_ORDER = ("commons", "id", "tipo", "titulo", "origem", "confianca_teto",
                  "evidencia", "tags", "substitui", "importado")
DECLARED_OPTIONAL = ("confianca_teto", "importado")
CARIMBO_ORDER = ("autor", "autor_rotulo", "via", "origem", "confianca", "versao", "criado",
                 "atualizado", "escrita", "conteudo_sha256")
ASSINATURA_ORDER = ("chave", "sobre", "sig", "em")
IMPORTADO_ORDER = ("espaco", "fonte", "fidelidade", "conteudo_original_sha256")
# fields a client might try to forge: never accepted as declared
WRITER_ONLY = ("carimbo", "assinatura", "confianca", "versao", "criado", "atualizado", "escrita",
               "via", "conteudo_sha256")

MAX_BODY = 256 * 1024
MAX_FRONTMATTER = 16 * 1024
MAX_TITLE = 200
MAX_REFS = 64
MAX_TAGS = 64
MAX_SUBSTITUI = 16
MAX_REF_LEN = 300

_SEG = r"[a-z0-9](?:[a-z0-9._-]{0,78}[a-z0-9])?"
PAGE_ID_RE = re.compile(rf"^(decisions|rules|lessons|sessions)(/{_SEG}){{1,6}}$")
TAG_RE = re.compile(r"^[\w.\-/:]{1,64}$", re.UNICODE)
GIT_REF_RE = re.compile(r"^git:([A-Za-z0-9._-]{1,64})@([0-9a-f]{7,40})$")
URL_REF_RE = re.compile(r"^url:https://[^\s]{1,280}$")
RELAY_REF_RE = re.compile(r"^relay:[A-Za-z0-9._:-]{1,120}$")
HUMAN_REF_RE = re.compile(r"^human:([^\s@]{1,80})@(\d{4}-\d{2}-\d{2})$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
AGENT_RE = re.compile(r"^agent:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")
KEY_RE = re.compile(r"^ed25519:[0-9a-f]{64}$")


# ── ids and refs ────────────────────────────────────────────────────────────
def check_id(page_id) -> str:
    if (not isinstance(page_id, str) or len(page_id) > 600 or not PAGE_ID_RE.match(page_id)
            or any(s in (".", "..") or s.startswith(".") for s in page_id.split("/"))
            or page_id.endswith(".md")):
        raise CommonsError("bad_id", f"invalid page id {page_id!r}: lowercase [a-z0-9._-] segments "
                           "under decisions/ rules/ lessons/ sessions/, 2-7 levels, <=80 chars each",
                           field="id")
    return page_id


def tipo_of(page_id: str) -> str:
    return FOLDER_TO_TIPO[page_id.split("/", 1)[0]]


def ref_kind(ref: str) -> str:
    """page | git | url | relay | human. Raises bad_field on anything else."""
    if PAGE_ID_RE.match(ref):
        return "page"
    for kind, rx in (("git", GIT_REF_RE), ("url", URL_REF_RE), ("relay", RELAY_REF_RE),
                     ("human", HUMAN_REF_RE)):
        if rx.match(ref):
            return kind
    raise CommonsError("bad_field", f"bad evidence ref {ref!r}", field="evidencia")


# ── quoting / serialization ─────────────────────────────────────────────────
def _needs_escape(ch: str) -> bool:
    o = ord(ch)
    if o < 0x20 or o == 0x7F or 0x80 <= o <= 0x9F:
        return True
    if o in (0x2028, 0x2029, 0xFEFF, 0x85):
        return True
    cat = unicodedata.category(ch)
    return cat in ("Cs", "Co", "Cn", "Zl", "Zp")


def q(s: str) -> str:
    """YAML double-quoted scalar with a fixed escape set (stable, re-typing impossible)."""
    out = ['"']
    for ch in s:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif _needs_escape(ch):
            o = ord(ch)
            out.append(f"\\x{o:02x}" if o <= 0xFF else (f"\\u{o:04x}" if o <= 0xFFFF else f"\\U{o:08x}"))
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _val(v) -> str:
    if isinstance(v, bool):
        raise TypeError("booleans are not part of the format")
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return q(v)
    if isinstance(v, list):
        return "[" + ", ".join(q(x) for x in v) + "]"
    raise TypeError(type(v))


def _block(d: dict, order) -> str:
    return "{" + ", ".join(f"{k}: {_val(d[k])}" for k in order if k in d) + "}"


def declared_lines(decl: dict) -> str:
    lines = []
    for k in DECLARED_ORDER:
        if k not in decl:
            continue
        if k == "importado":
            lines.append(f"importado: {_block(decl[k], IMPORTADO_ORDER)}\n")
        else:
            lines.append(f"{k}: {_val(decl[k])}\n")
    return "".join(lines)


def canonical_bytes(decl: dict, corpo: str) -> bytes:
    return b"commons-canon-1\n" + declared_lines(decl).encode("utf-8") + b"---\n" + corpo.encode("utf-8")


def conteudo_sha256(decl: dict, corpo: str) -> str:
    return hashlib.sha256(canonical_bytes(decl, corpo)).hexdigest()


def frontmatter_text(decl: dict, carimbo: dict | None, assinatura: dict | None) -> str:
    s = declared_lines(decl)
    if carimbo is not None:
        s += f"carimbo: {_block(carimbo, CARIMBO_ORDER)}\n"
    if assinatura is not None:
        s += f"assinatura: {_block(assinatura, ASSINATURA_ORDER)}\n"
    return s


def serialize(decl: dict, corpo: str, carimbo: dict | None = None, assinatura: dict | None = None) -> bytes:
    return ("---\n" + frontmatter_text(decl, carimbo, assinatura) + "---\n").encode("utf-8") + corpo.encode("utf-8")


# ── validation of declared fields ───────────────────────────────────────────
def _str1(name, v, maxlen) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > maxlen or "\n" in v or "\r" in v:
        raise CommonsError("bad_field", f"{name} must be a single-line string of 1-{maxlen} chars", field=name)
    return v


def _str_list(name, v, maxn) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list):
        raise CommonsError("bad_field", f"{name} must be a list", field=name)
    if len(v) > maxn:
        raise CommonsError("too_large", f"{name} has {len(v)} items, max {maxn}", field=name)
    out = []
    for x in v:
        out.append(_str1(name, x, MAX_REF_LEN))
    if len(set(out)) != len(out):
        raise CommonsError("bad_field", f"{name} has duplicates", field=name)
    return out


def check_body(corpo) -> str:
    if not isinstance(corpo, str):
        raise CommonsError("bad_body", "corpo must be a string", field="corpo")
    if "\x00" in corpo:
        raise CommonsError("bad_body", "corpo contains NUL", field="corpo")
    try:
        b = corpo.encode("utf-8")
    except UnicodeEncodeError:
        raise CommonsError("bad_body", "corpo is not valid UTF-8 (lone surrogate)", field="corpo") from None
    if len(b) > MAX_BODY:
        raise CommonsError("too_large", f"corpo is {len(b)} bytes, max {MAX_BODY}", field="corpo")
    return corpo


def validate_declarado(page_id: str, d: dict, *, allow_importado: bool = False) -> dict:
    """Normalize and validate declared fields. Raises CommonsError with the exact code."""
    check_id(page_id)
    if not isinstance(d, dict):
        raise CommonsError("bad_field", "declared fields must be a mapping")
    for k in d:
        if k in WRITER_ONLY:
            raise CommonsError("bad_field", f"{k} is written by the writer, never by a client", field=k)
        if k not in DECLARED_ORDER:
            raise CommonsError("bad_field", f"unknown field {k!r}", field=k)
    c = d.get("commons")
    if c != FORMAT or isinstance(c, bool):
        raise CommonsError("commons_unsupported", f"commons must be {FORMAT}, got {c!r}", field="commons")
    if d.get("id") != page_id:
        raise CommonsError("id_mismatch", f"id {d.get('id')!r} != path {page_id!r}", field="id")
    tipo = tipo_of(page_id)
    if d.get("tipo") != tipo:
        raise CommonsError("tipo_mismatch", f"tipo {d.get('tipo')!r} != folder ({tipo})", field="tipo")
    out = {"commons": FORMAT, "id": page_id, "tipo": tipo,
           "titulo": _str1("titulo", d.get("titulo"), MAX_TITLE)}
    o = d.get("origem")
    if o in ("import", "hook"):
        raise CommonsError("origem_not_allowed", f"origem {o!r} cannot be declared", field="origem")
    if o not in ORIGENS_DECLARADAS:
        raise CommonsError("bad_origem", f"origem must be one of {ORIGENS_DECLARADAS}", field="origem")
    out["origem"] = o
    if "confianca_teto" in d:
        t = d["confianca_teto"]
        if t not in CONFIANCAS:
            raise CommonsError("bad_confianca", f"confianca_teto must be one of {CONFIANCAS}",
                               field="confianca_teto")
        out["confianca_teto"] = t
    ev = _str_list("evidencia", d.get("evidencia"), MAX_REFS)
    for r in ev:
        ref_kind(r)
    out["evidencia"] = ev
    tags = _str_list("tags", d.get("tags"), MAX_TAGS)
    for t in tags:
        if not TAG_RE.match(t):
            raise CommonsError("bad_field", f"bad tag {t!r}", field="tags")
    out["tags"] = tags
    sub = _str_list("substitui", d.get("substitui"), MAX_SUBSTITUI)
    for s in sub:
        try:
            check_id(s)
        except CommonsError:
            raise CommonsError("bad_field", f"substitui target {s!r} is not a page id", field="substitui") from None
    out["substitui"] = sub
    if "importado" in d:
        if not allow_importado:
            raise CommonsError("bad_field", "importado is set only by the import (via=import)", field="importado")
        im = d["importado"]
        if not isinstance(im, dict) or set(im) - set(IMPORTADO_ORDER) or not {"espaco", "fonte", "fidelidade"} <= set(im):
            raise CommonsError("bad_field", "bad importado block", field="importado")
        if im["fidelidade"] not in FIDELIDADES:
            raise CommonsError("bad_field", "bad importado.fidelidade", field="importado")
        if im["fidelidade"] == "reconstruida" and not SHA_RE.match(str(im.get("conteudo_original_sha256", ""))):
            raise CommonsError("bad_field", "reconstruida needs conteudo_original_sha256", field="importado")
        out["importado"] = {k: _str1(f"importado.{k}", im[k], 200) for k in IMPORTADO_ORDER if k in im}
    if tipo == "rule" and not ev:
        raise CommonsError("needs_evidence", "a rule needs at least one evidencia ref", field="evidencia")
    if len(declared_lines(out).encode("utf-8")) > MAX_FRONTMATTER:
        raise CommonsError("too_large", f"frontmatter over {MAX_FRONTMATTER} bytes", field="frontmatter")
    return out


def _check_carimbo(c) -> dict:
    if not isinstance(c, dict) or set(c) != set(CARIMBO_ORDER):
        raise CommonsError("bad_field", "carimbo must have exactly the writer's fields", field="carimbo")
    ok = (AGENT_RE.match(str(c["autor"])) and isinstance(c["autor_rotulo"], str) and c["via"] in VIAS
          and c["origem"] in ORIGENS_CARIMBO and c["confianca"] in CONFIANCAS
          and isinstance(c["versao"], int) and not isinstance(c["versao"], bool) and c["versao"] >= 1
          and TS_RE.match(str(c["criado"])) and TS_RE.match(str(c["atualizado"]))
          and isinstance(c["escrita"], str) and SHA_RE.match(str(c["conteudo_sha256"])))
    if not ok:
        raise CommonsError("bad_field", "malformed carimbo", field="carimbo")
    return dict(c)


def _check_assinatura(a) -> dict:
    if not isinstance(a, dict) or set(a) != set(ASSINATURA_ORDER) or not KEY_RE.match(str(a["chave"])) \
            or not SHA_RE.match(str(a["sobre"])) or not isinstance(a["sig"], str) or not isinstance(a["em"], str):
        raise CommonsError("bad_field", "malformed assinatura", field="assinatura")
    return dict(a)


# ── parsing ─────────────────────────────────────────────────────────────────
_LoaderBase = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _StrictLoader(_LoaderBase):  # pyright: ignore[reportGeneralTypeIssues]
    pass


def _no_dupes(loader, node, deep=False):
    keys = set()
    for k, _ in node.value:
        kv = loader.construct_object(k, deep=deep)
        if kv in keys:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key {kv!r}", k.start_mark)
        keys.add(kv)
    return loader.construct_mapping(node, deep=deep)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_dupes)


@dataclass
class Page:
    id: str
    declarado: dict
    corpo: str
    carimbo: dict | None = None
    assinatura: dict | None = None
    raw_sha256: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def tipo(self) -> str:
        return self.declarado["tipo"]

    def conteudo_sha256(self) -> str:
        return conteudo_sha256(self.declarado, self.corpo)

    def to_bytes(self) -> bytes:
        return serialize(self.declarado, self.corpo, self.carimbo, self.assinatura)


def split(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\xef\xbb\xbf"):
        raise CommonsError("bad_format", "file starts with a BOM; it must start with '---'")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise CommonsError("bad_format", "file is not UTF-8") from None
    if not text.startswith("---\n"):
        raise CommonsError("no_frontmatter", "file must start with '---\\n'")
    end = text.find("\n---\n", 3)
    if end < 0:
        raise CommonsError("no_frontmatter", "frontmatter has no closing '---'")
    return text[4:end + 1], text[end + 5:]


def parse(raw: bytes, expect_id: str | None = None) -> Page:
    """Parse a page file. F3: errors carry the code and field only, never text or values from the file."""
    try:
        return _parse(raw, expect_id)
    except CommonsError as e:
        raise CommonsError(e.code, f"invalid page file ({e.code}" + (f", field {e.field})" if e.field else ")"),
                           field=e.field) from None


def _parse(raw: bytes, expect_id: str | None = None) -> Page:
    fm, corpo = split(raw)
    if len(fm.encode("utf-8")) > MAX_FRONTMATTER + 4096:      # declared cap + room for the writer's blocks
        raise CommonsError("too_large", "frontmatter too large", field="frontmatter")
    try:
        data = yaml.load(fm, Loader=_StrictLoader)  # nosec B506
    except yaml.YAMLError as e:
        raise CommonsError("bad_yaml", f"frontmatter is not valid YAML: {str(e)[:200]}") from None
    if not isinstance(data, dict):
        raise CommonsError("bad_yaml", "frontmatter must be a mapping")
    if data.get("commons") != FORMAT or isinstance(data.get("commons"), bool):
        raise CommonsError("commons_unsupported", f"commons must be {FORMAT}, got {data.get('commons')!r}",
                           field="commons")
    pid = data.get("id")
    if expect_id is not None and pid != expect_id:
        raise CommonsError("id_mismatch", f"id {pid!r} != path {expect_id!r}", field="id")
    carimbo = data.pop("carimbo", None)
    assinatura = data.pop("assinatura", None)
    pid = check_id(pid)
    decl = validate_declarado(pid, data, allow_importado=True)
    check_body(corpo)
    pg = Page(pid, decl, corpo,
              _check_carimbo(carimbo) if carimbo is not None else None,
              _check_assinatura(assinatura) if assinatura is not None else None,
              hashlib.sha256(raw).hexdigest())
    return pg


def canonical_json(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def conf_rank(c: str) -> int:
    """0 = strongest (measured)."""
    return CONFIANCAS.index(c)


def conf_min(a: str, b: str) -> str:
    return CONFIANCAS[max(conf_rank(a), conf_rank(b))]
