"""The weakest-hop Cypher query gives the same answer in Python and in the browser."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from evidence_graph import Graph                                         # noqa: E402
from evidence_graph.cypher_paths import (disagreements, weakest_hop_paths,  # noqa: E402
                                         weakest_hop_query)

NODE_SCRIPT = r"""
import fs from 'fs';
import { pathToFileURL } from 'url';
const web = process.argv[2], queryFile = process.argv[3];
const mod = await import(pathToFileURL(web + '/vendor/relate-wasm/relate.js').href);
await mod.default({ module_or_path: fs.readFileSync(web + '/vendor/relate-wasm/relate_bg.wasm') });
const B = JSON.parse(fs.readFileSync(web + '/wasm/bundle.json', 'utf8'));
const db = new mod.RelateDb();
for (const [c, p] of B.statements) {
  const r = JSON.parse(db.execute(c, JSON.stringify(p)));
  if (r.error) throw new Error(r.error);
}
const r = JSON.parse(db.execute(fs.readFileSync(queryFile, 'utf8'), null));
if (r.error) throw new Error(r.error);
console.log(JSON.stringify(r.rows));
"""


@pytest.fixture(scope="module")
def g():
    graph = Graph()
    yield graph
    graph.close()


def test_cypher_agrees_with_python_rules(g):
    rows = weakest_hop_paths(g)
    assert len(rows) == 257
    assert disagreements(g, rows) == []


def test_olax_chain_follows_its_disease_hop(g):
    """Both Afzelin chains have two VERIFIED hops. The signed disease edge carries one
    of them to VERIFIED; the unsigned one still caps its path at UNASSESSED."""
    rows = weakest_hop_paths(g, "Olax")
    afzelin = [r for r in rows if r["target"] == "NF-kB"]
    assert len(afzelin) == 2
    assert all(r["plant_hop"] == "VERIFIED" and r["target_hop"] == "VERIFIED"
               for r in afzelin)
    by_disease = {r["disease"]: r for r in afzelin}
    assert by_disease["chronic myelogenous leukemia"]["path_tag"] == "VERIFIED"
    assert by_disease["inflammation"]["path_tag"] == "UNASSESSED"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node for the WASM build")
def test_same_query_same_answer_in_the_browser_build(g):
    key = lambda r: (r["species_key"], r["compound_key"], r["target_key"],  # noqa: E731
                     r["disease_key"], r["plant_hop"], r["target_hop"],
                     r["disease_hop"], r["path_tag"])
    with tempfile.TemporaryDirectory() as tmp:
        script = os.path.join(tmp, "run.mjs")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(NODE_SCRIPT)
        out = subprocess.run(["node", script, os.path.join(HERE, "web"),
                              os.path.join(HERE, "cypher", "weakest_hop.cypher")],
                             capture_output=True, text=True, timeout=300, check=True)
    browser = sorted(map(key, json.loads(out.stdout)), key=str)
    python = sorted(map(key, weakest_hop_paths(g)), key=str)
    assert browser == python


def test_query_file_is_read_only():
    q = weakest_hop_query().lower()
    for verb in ("create ", "merge ", "delete ", "set ", "remove ", "detach "):
        assert verb not in q


def test_signing_a_disease_link_completes_the_olax_path(tmp_path):
    """A disease sign-off on a copy of the store turns the Olax mannii -> Afzelin ->
    NF-kB -> CML path VERIFIED, and Python and Cypher still agree on every path."""
    import relate
    from evidence_graph.disease_signoffs import SET_SIGNOFF
    store = tmp_path / "copy.rl"
    shutil.copy(os.path.join(HERE, "data", "nigerian_kg.rl"), store)
    conn = relate.connect(str(store))
    conn.execute(SET_SIGNOFF, {"target_key": "target:1", "disease_key": "disease:3",
                               "pmid": "9531535", "citation": "test",
                               "finding": "test", "signed_by": "test",
                               "signed_date": "2026-12-11"})
    conn.commit()
    conn.close()
    with Graph(str(store)) as g2:
        rows = weakest_hop_paths(g2)
        assert disagreements(g2, rows) == []
        olax = [r for r in rows if r["plant"] == "Olax mannii"
                and r["disease_key"] == "disease:3"]
        assert olax and all(r["path_tag"] == "VERIFIED" and r["asserted"] for r in olax)
        assert g2.hop_target_disease("target:1", "disease:2").tag == "UNASSESSED"
