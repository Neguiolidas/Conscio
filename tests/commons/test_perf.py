"""T-PERF [C7]: 10,000 synthetic pages (~2 KB body), rebuild from zero <= 120 s, search p95 <= 50 ms
(200 queries from the fixed set, warm). Marked slow; numbers go into the delivery report."""
import json
import os
import random
import time

import pytest
from conftest import HERE, ident
from test_index import QUERIES, bulk

from conscio_commons.api import Commons

N = int(os.environ.get("COMMONS_PERF_N", "10000"))
WORDS = ["gate", "decisão", "relay", "alfa", "beta", "hash", "v4.15", "a3f9c2", "memória", "índice", "ponte", "promoção", "assinatura", "thread", "wake", "sessão", "tailscale", "funnel", "gitea", "commit", "regra", "lição", "quarentena", "skill", "token", "o", "a", "de", "que", "com", "para", "sem", "quando", "depois", "antes", "agente", "servidor", "cliente", "teste", "página", "dono", "erro", "versão"]


@pytest.mark.slow
def test_perf(root):
    rnd = random.Random(7)
    cm = Commons(root, ident("perf@h"), via="mcp")
    t0 = time.monotonic()
    reqs = []
    for i in range(N):
        corpo = " ".join(rnd.choice(WORDS) for _ in range(330)) + "\n"          # ~2 KB
        reqs.append((f"lessons/perf/b{i // 1000}/p{i:05d}", {"titulo": " ".join(rnd.sample(WORDS, 4)),
                                                            "origem": "agent"}, corpo, {"create_only": True}))
    out = []
    for k in range(0, N, 1000):
        out += bulk(cm, root, reqs[k:k + 1000])
    load_s = time.monotonic() - t0
    assert all(r["ok"] for r in out)
    t0 = time.monotonic()
    r = cm.rebuild(wait_s=600)
    rebuild_s = time.monotonic() - t0
    assert r["ok"] and r["result"]["pages"] == N
    qs = (QUERIES * 10)[:200]
    for q in qs[:20]:
        cm.search(q)                                                            # warm
    lat = []
    for q in qs:
        t = time.perf_counter()
        assert cm.search(q, limit=20)["ok"]
        lat.append((time.perf_counter() - t) * 1000)
    lat.sort()
    p50, p95, mx = lat[99], lat[189], lat[-1]
    res = {"pages": N, "load_via_writer_s": round(load_s, 1), "rebuild_s": round(rebuild_s, 2),
           "search_ms": {"p50": round(p50, 2), "p95": round(p95, 2), "max": round(mx, 2)},
           "floor": {"rebuild_s": 120, "search_p95_ms": 50}}
    (HERE / "perf-result.json").write_text(json.dumps(res, indent=1))
    print("T-PERF", json.dumps(res))
    assert rebuild_s <= 120, res
    assert p95 <= 50, res
