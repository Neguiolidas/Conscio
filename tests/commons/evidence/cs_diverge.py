"""T-CS-DIVERGE / T-IMPORT-FID evidence against the stock conscio 4.12.0 ContentStore (no Commons code involved).
Run: python evidence/cs_diverge.py  (writes under /tmp/csx)"""
import hashlib
import random
import shutil
from pathlib import Path

from conscio.content_store import ContentStore

D = Path("/tmp/csx"); shutil.rmtree(D, ignore_errors=True); D.mkdir()
print("== (a) same body under two labels")
cs = ContentStore(D / "a.db")
r1 = cs.index_ex("page-A", "texto identico sobre gitea", "reference")
r2 = cs.index_ex("page-B", "texto identico sobre gitea", "reference")
print("  page-A:", r1.status, "source", r1.source_id, "| page-B:", r2.status, "source", r2.source_id)
print("  labels stored:", [r[0] for r in cs.db.execute("select label from sources")])
print("  search 'gitea' titles:", [h.title for h in cs.search("gitea", limit=5)])
print("== (b) incremental updates vs fresh build, same final corpus, seed 3")
rnd = random.Random(3)
W = ["gate", "relay", "ponte", "skill", "quarentena", "handoff", "brief", "regra", "licao", "sessao", "alfa", "beta", "gama", "tailscale", "funnel", "gitea", "commit", "teste"]
docs = {f"p{i}": " ".join(rnd.choice(W) for _ in range(rnd.randint(5, 80))) for i in range(80)}
inc = ContentStore(D / "inc.db")
for k, v in docs.items(): inc.index(k, v, "reference")
for _ in range(3):
    for k in rnd.sample(list(docs), 30):
        docs[k] = " ".join(rnd.choice(W) for _ in range(rnd.randint(5, 80))); inc.index(k, docs[k], "reference")
fresh = ContentStore(D / "fresh.db")
for k, v in docs.items(): fresh.index(k, v, "reference")
qs = ["gate", "alfa beta", "tailscale funnel", "regra", "ponte skill", "commit teste", "gama"]
diff = 0
for q in qs:
    a = [(h.title, round(h.rank, 5)) for h in inc.search(q, limit=15)]
    b = [(h.title, round(h.rank, 5)) for h in fresh.search(q, limit=15)]
    if a != b:
        diff += 1
        i = next(i for i, (x, y) in enumerate(zip(a, b)) if x != y)
        print(f"  {q!r}: diverges at rank {i+1}: incremental {a[i:i+2]} vs fresh {b[i:i+2]}")
print(f"  queries differing: {diff}/{len(qs)}; chunk rows incremental={inc.db.execute('select count(*) from chunks').fetchone()[0]}"
      f" fresh={fresh.db.execute('select count(*) from chunks').fetchone()[0]}"
      f" tombstones={inc.db.execute('select count(*) from source_tombstones').fetchone()[0]}")
print("== (c) can the original text be rebuilt from chunks? (import fidelity)")
cs = ContentStore(D / "fid.db"); rnd = random.Random(1); W8 = W[:8]
samples = {"short": "uma linha so",
           "md-headings": "# A\n\n" + "texto " * 300 + "\n\n## B\n\n" + "mais " * 500 + "\n\n### C\nfim\n",
           "long-para": " ".join(rnd.choice(W8) for _ in range(1500)),
           "paras": "\n\n".join(" ".join(rnd.choice(W8) for _ in range(rnd.randint(20, 200))) for _ in range(20)),
           "yaml": "\n".join(f"k{i}: {' '.join(rnd.choice(W8) for _ in range(30))}" for i in range(80))}
for name, text in samples.items():
    ct = "yaml" if name == "yaml" else ("markdown" if name.startswith("md") else "prose")
    sid = cs.index(name, text, "reference", content_type=ct)
    chunks = [r[0] for r in cs.db.execute("select content from chunks where source_id=? order by rowid", (sid,))]
    h = cs.db.execute("select content_hash from sources where id=?", (sid,)).fetchone()[0]
    ok = [repr(j) for j in ["", "\n", "\n\n"] if hashlib.sha256(j.join(chunks).encode()).hexdigest() == h]
    print(f"  {name:12} chunks={len(chunks):2} joiners that reproduce content_hash: {ok or 'NONE (lossy)'}")
