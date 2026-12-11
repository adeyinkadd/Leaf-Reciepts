"""Load data/subgraph.json into a Relate SINGLE-FILE store (.rl).

Idempotent: deletes any existing store file, rebuilds, verifies live counts
against the JSON manifest, and refuses to finish if they disagree.

    python tools/load_relate.py [subgraph.json] [store.rl]
"""
import json, os, sys, re
import relate

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "data", "subgraph.json")
STORE = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "data", "nigerian_kg.rl")

data = json.load(open(SRC))
nodes, edges, manifest = data["nodes"], data["edges"], data["manifest"]

for suffix in ("", "-wal", ".wal", "-lock"):
    p = STORE + suffix
    if os.path.exists(p):
        os.remove(p)
os.makedirs(os.path.dirname(STORE) or ".", exist_ok=True)

SAFE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

def clean(props):
    out = {}
    for k, v in props.items():
        if v is None or v == "":
            continue
        if not SAFE.match(k):
            continue
        out[k] = v if isinstance(v, (int, float, bool, str)) else str(v)
    return out

conn = relate.connect(STORE)

n_created = 0
for n in nodes:
    p = clean(n["props"])
    p["key"] = n["key"]
    assign = ", ".join(f"{k}: ${k}" for k in p)
    conn.execute(f"CREATE (:{n['label']} {{{assign}}})", p)
    n_created += 1

e_created = 0
for e in edges:
    p = clean(e["props"])
    assign = (" {" + ", ".join(f"{k}: $p_{k}" for k in p) + "}") if p else ""
    params = {"a": e["from"], "b": e["to"], **{f"p_{k}": v for k, v in p.items()}}
    conn.execute(
        f"MATCH (a {{key: $a}}), (b {{key: $b}}) CREATE (a)-[:{e['type']}{assign}]->(b)",
        params)
    e_created += 1

# curator sign-offs on target -> disease edges (data/disease_signoffs.csv)
sys.path.insert(0, HERE)
from evidence_graph.disease_signoffs import statements as signoff_statements  # noqa: E402
for cypher, params in signoff_statements():
    conn.execute(cypher, params)

conn.commit()

live_nodes = list(conn.execute("MATCH (n) RETURN labels(n)[0] AS l, count(n) AS c"))
live_edges = list(conn.execute("MATCH ()-[r]->() RETURN type(r) AS t, count(r) AS c"))
ln = {r["l"]: r["c"] for r in live_nodes}
le = {r["t"]: r["c"] for r in live_edges}
conn.close()

print(f"store: {STORE}  ({os.path.getsize(STORE):,} bytes)")
print("nodes created:", n_created, "| edges created:", e_created)
print("live node counts:", json.dumps(ln, indent=1, sort_keys=True))
print("live edge counts:", json.dumps(le, indent=1, sort_keys=True))
assert ln == manifest["node_counts"], f"node mismatch\nlive={ln}\nmanifest={manifest['node_counts']}"
assert le == manifest["edge_counts"], f"edge mismatch\nlive={le}\nmanifest={manifest['edge_counts']}"
print("VERIFIED: live store matches export manifest exactly.")
