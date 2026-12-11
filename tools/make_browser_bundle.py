"""Build the browser bundle: web/wasm/bundle.json.

The browser page runs the real Relate engine (WebAssembly) and issues real Cypher
against it. What it does NOT do is re-implement the tagging rules in JavaScript -
that would be a second source of truth that could silently drift. Instead the tags
are computed once here, by the same Python rules the server uses, and shipped
alongside the graph.

    python tools/make_browser_bundle.py
"""
from __future__ import annotations

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from evidence_graph import Graph, STRENGTH            # noqa: E402
from evidence_graph.disease_signoffs import statements as signoff_statements  # noqa: E402

SRC = os.path.join(HERE, "data", "subgraph.json")
OUT = os.path.join(HERE, "web", "wasm", "bundle.json")
SAFE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def clean(props):
    out = {}
    for k, v in props.items():
        if v is None or v == "" or not SAFE.match(k):
            continue
        out[k] = v if isinstance(v, (int, float, bool, str)) else str(v)
    return out


def statements(data):
    """The same CREATE sequence tools/load_relate.py runs, as data."""
    stmts = []
    for n in data["nodes"]:
        p = clean(n["props"])
        p["key"] = n["key"]
        assign = ", ".join("%s: $%s" % (k, k) for k in p)
        stmts.append(["CREATE (:%s {%s})" % (n["label"], assign), p])
    for e in data["edges"]:
        p = clean(e["props"])
        assign = (" {" + ", ".join("%s: $p_%s" % (k, k) for k in p) + "}") if p else ""
        params = {"a": e["from"], "b": e["to"]}
        params.update(("p_%s" % k, v) for k, v in p.items())
        stmts.append(["MATCH (a {key: $a}), (b {key: $b}) "
                      "CREATE (a)-[:%s%s]->(b)" % (e["type"], assign), params])
    stmts += signoff_statements()
    return stmts


def main():
    data = json.load(open(SRC))
    g = Graph()
    try:
        links = {}
        pairs = g.q("""
            MATCH (c:Compound)-[:HAS_EVIDENCE]->(:Evidence)-[:EVIDENCE_FOR_TARGET]->(t:Target)
            RETURN DISTINCT c.key AS c, t.key AS t""")
        pairs += g.q("""
            MATCH (c:Compound)-[:SUBJECT_OF]->(h:Hypothesis)-[:PREDICTS_TARGET]->(t:Target)
            WHERE h.status='proposed' RETURN DISTINCT c.key AS c, t.key AS t""")
        for p in {(r["c"], r["t"]) for r in pairs}:
            hop = g.hop_compound_target(p[0], p[1])
            d = hop.as_dict()
            links["%s|%s" % p] = {"tag": d["tag"], "reason": d["reason"],
                                  "citations": d["citations"], "detail": d["detail"],
                                  "style": d["style"]}
        species_hops = {}
        for r in g.q("MATCH (c:Compound)-[:ISOLATED_FROM]->(s:Species) "
                     "RETURN c.key AS c, s.key AS s"):
            hop = g.hop_compound_species(r["c"], r["s"])
            species_hops["%s|%s" % (r["c"], r["s"])] = {"tag": hop.tag,
                                                        "reason": hop.reason,
                                                        "style": hop.style}
        disease_hops = {}
        for r in g.q("MATCH (t:Target)-[:RELEVANT_TO_DISEASE]->(d:Disease) "
                     "RETURN t.key AS t, d.key AS d"):
            hop = g.hop_target_disease(r["t"], r["d"])
            disease_hops["%s|%s" % (r["t"], r["d"])] = {"tag": hop.tag,
                                                        "reason": hop.reason,
                                                        "style": hop.style}
        dependents = {}
        for key in links:
            c, t = key.split("|")
            dep = g.dependents(c, t)
            if dep:
                dependents[key] = [{"hypothesis_id": d["hypothesis_id"],
                                    "subject": d["subject"],
                                    "confidence": d["confidence"]} for d in dep]
        bundle = {
            "generated_from": data["manifest"]["source_artifact_version"],
            "node_counts": data["manifest"]["node_counts"],
            "edge_counts": data["manifest"]["edge_counts"],
            "strength": {k: v for k, v in STRENGTH.items() if k},
            "statements": statements(data),
            "links": links, "species_hops": species_hops,
            "disease_hops": disease_hops, "dependents": dependents,
        }
    finally:
        g.close()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(bundle, f, separators=(",", ":"), default=str)
    print("wrote %s (%.1f MB): %d statements, %d tagged links, %d species hops, "
          "%d disease hops" % (os.path.relpath(OUT, HERE),
                               os.path.getsize(OUT) / 1e6, len(bundle["statements"]),
                               len(links), len(species_hops), len(disease_hops)))


if __name__ == "__main__":
    main()
