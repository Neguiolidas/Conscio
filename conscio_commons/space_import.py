"""Import a Conscio space's ContentStore into the Commons. Spec §7.3. Read-only on the space.

Each live source -> lessons/import/<category>/<label-slug>-<source_id>, via=import,
carimbo.origem=import, confianca=none. The text is rebuilt from the source's chunks
(its own category, rowid order) by trying the joiners "", "\\n", "\\n\\n" in that
order; the first whose sha256 equals sources.content_hash wins -> fidelidade: exata.
None matches -> fidelidade: reconstruida + conteudo_original_sha256 (the space's
content_hash), both inside the page's `importado:` block.
Accounting must close: importadas + sum(puladas) + tombstoned == fontes.
Re-running imports nothing new (create_only on deterministic ids).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

from .api import Commons

_SLUG = re.compile(r"[^a-z0-9]+")
JOINERS = ("", "\n", "\n\n")


def _slug(s: str, n: int = 50) -> str:
    s = _SLUG.sub("-", (s or "").lower()).strip("-")
    return s[:n].strip("-") or "item"


def reconstruct(chunks: list[str], content_hash: str | None) -> tuple[str, str]:
    for j in JOINERS:
        t = j.join(chunks)
        if content_hash and hashlib.sha256(t.encode()).hexdigest() == content_hash:
            return t, "exata"
    return "\n\n".join(chunks), "reconstruida"


def import_space(cm: Commons, space: str | Path, content_db: str | Path | None = None) -> dict:
    space = Path(space)
    db = Path(content_db) if content_db else space / "content_store.db"
    if not db.exists():
        raise FileNotFoundError(f"{db} not found")
    try:
        iid = json.loads((space / "instance.json").read_text())["instance_id"]
    except Exception:
        iid = hashlib.sha256(str(db.resolve()).encode()).hexdigest()[:12]
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    out = {"fontes": 0, "importadas": 0, "tombstoned": 0, "puladas": {}, "exata": 0, "reconstruida": 0,
           "erros": []}

    def skip(reason):
        out["puladas"][reason] = out["puladas"].get(reason, 0) + 1

    try:
        tomb = {r[0] for r in conn.execute("SELECT source_id FROM source_tombstones")}
        sources = conn.execute("SELECT id, label, source_category, content_hash FROM sources ORDER BY id").fetchall()
        for sid, label, cat, chash in sources:
            out["fontes"] += 1
            if sid in tomb:
                out["tombstoned"] += 1
                continue
            chunks = [r[0] for r in conn.execute(
                "SELECT content FROM chunks WHERE source_id = ? AND source_category IS ? ORDER BY rowid",
                (sid, cat))]
            if not chunks:
                skip("vazia")
                continue
            corpo, fid = reconstruct(chunks, chash)
            pid = f"lessons/import/{_slug(cat or 'misc', 40)}/{_slug(label)}-{sid}"
            imp = {"espaco": str(iid), "fonte": str(sid), "fidelidade": fid}
            if fid == "reconstruida":
                imp["conteudo_original_sha256"] = chash if chash and re.fullmatch(r"[0-9a-f]{64}", chash) else \
                    hashlib.sha256(b"").hexdigest()
            fields = {"titulo": (label or f"source {sid}").replace("\n", " ").replace("\r", " ")[:200].strip()
                      or f"source {sid}", "origem": "tool_result", "tags": ["import", _slug(cat or "misc", 60)],
                      "importado": imp}
            r = cm.write(pid, fields, corpo, create_only=True, _via="import",
                         request_id=f"imp-{hashlib.sha256(f'{iid}/{sid}/{chash}'.encode()).hexdigest()[:40]}")
            if r["ok"]:
                if any(w["code"] == "already_applied" for w in r["warnings"]):
                    skip("existente")
                else:
                    out["importadas"] += 1
                    out[fid] += 1
            elif r["error"]["code"] == "exists":
                skip("existente")
            else:
                skip(f"erro:{r['error']['code']}")
                out["erros"].append({"fonte": sid, "code": r["error"]["code"], "message": r["error"]["message"]})
    finally:
        conn.close()
    out["fecha"] = out["importadas"] + sum(out["puladas"].values()) + out["tombstoned"] == out["fontes"]
    return out
