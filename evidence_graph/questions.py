"""The prepared demo questions. No LLM, no API key, no network.

Each question returns a dict of machine-checkable facts so tests/test_quickstart.py
and verify.py can assert on the answers rather than on printed text.
"""
from __future__ import annotations

from .core import Path
from .impact import simulate_rejection
from .report import hr, wrap, show_hop, show_path, show_card

MAO_B = "target:144"
BIOCHANIN = "candidate_pool:166"
GENISTEIN = "candidate_pool:1045"
BETA_AMYRIN = "compounds:1"
CB1 = "target:3"
OLAX = "species:1"
AFZELIN = "compounds:2"
NFKB = "target:1"
LUPEOL = "candidate_pool:421"
CATECHIN_RACEMATE = "candidate_pool:82"
ARGINASE_RACEMATE_TARGET = None   # resolved at run time


def q1_mao_b(g, quiet=False):
    """Biochanin A and MAO-B: the headline verified link."""
    card = g.check_link(BIOCHANIN, MAO_B)
    if not quiet:
        show_card(card)
    return {"tag": card["tag"],
            "pmids": [c["pmid"] for c in card["citations"]],
            "compound": card["compound"]["name"], "target": card["target"]["name"]}


def q2_beta_amyrin(g, quiet=False):
    """The disputed CB1 mechanism, both sides shown."""
    hop = g.hop_compound_target(BETA_AMYRIN, CB1)
    if not quiet:
        show_hop(hop, "Beta-amyrin  ->  CB1 (CNR1)")
        print()
        print(wrap("full evidence trail, as stored:", 2))
        for e in sorted(hop.evidence, key=lambda x: x["evidence_id"]):
            print(wrap("ev%s | %s | direction=%s | %s | PMID %s"
                       % (e["evidence_id"], e["assessment"], e["direction"],
                          e["study_type"], e["pmid"])))
            print(wrap(e["key_finding"], 10))
        for r in g.q("""MATCH (c:Compound)-[:HAS_EVIDENCE]->(a:Evidence)-[r]->(b:Evidence)
                        WHERE c.key=$k
                        RETURN a.evidence_id AS a, type(r) AS t, b.evidence_id AS b""",
                     {"k": BETA_AMYRIN}):
            print(wrap("ev%s %s ev%s" % (r["a"], r["t"], r["b"])))
        print()
        print(wrap("the onward path to disease, hop by hop:", 2))
    paths = []
    for d in g.q("""MATCH (t:Target)-[:RELEVANT_TO_DISEASE]->(d:Disease)
                    WHERE t.key=$k RETURN d.key AS dk, d.name AS dn""", {"k": CB1}):
        p = Path([g.hop_compound_species(BETA_AMYRIN, OLAX), hop,
                  g.hop_target_disease(CB1, d["dk"])],
                 ["Olax mannii", "Beta-amyrin", "CB1", d["dn"]])
        paths.append(p)
        if not quiet:
            show_path(p)
    return {"tag": hop.tag,
            "supporting": sum(1 for e in hop.evidence
                              if e["assessment"] == "VERIFIED"
                              and (e["direction"] or "") != "refutes"),
            "refuting": sum(1 for e in hop.evidence
                            if e["assessment"] == "VERIFIED"
                            and (e["direction"] or "") == "refutes"),
            "path_tags": [p.tag for p in paths]}


def q3_hypothesis_only(g, quiet=False):
    """The honest 'no verified evidence, only a hypothesis' answer."""
    hop = g.hop_compound_target(GENISTEIN, MAO_B)
    verified_elsewhere = g.q("""
        MATCH (c:Compound)-[:HAS_EVIDENCE]->(e:Evidence)-[:EVIDENCE_FOR_TARGET]->(t:Target)
        WHERE c.key=$k AND e.assessment='VERIFIED'
        RETURN t.name AS target, t.gene_symbol AS gene, e.pmid AS pmid""",
                             {"k": GENISTEIN})
    if not quiet:
        show_hop(hop, "Genistein  ->  Monoamine oxidase B")
        print()
        print(wrap("what the graph does support for this compound:", 2))
        for r in verified_elsewhere:
            print(wrap("[VERIFIED] Genistein -> %s (%s) - PMID %s"
                       % (r["target"], r["gene"] or "no gene symbol", r["pmid"])))
        print(wrap("MAO-B (target:144) and monoamine oxidase A (target:59) are distinct "
                   "nodes here. The verified row is the second one; it does not "
                   "transfer to MAO-B."))
    return {"tag": hop.tag, "refused": hop.tag == "HYPOTHESIS",
            "hypothesis_ids": [h["hypothesis_id"] for h in hop.hypotheses],
            "verified_elsewhere": [r["pmid"] for r in verified_elsewhere]}


def q4_plant_to_disease(g, quiet=False):
    """Four-step path, tagged hop by hop, weakest hop wins."""
    paths = [p for p in g.paths_from(OLAX) if len(p.labels) == 4]
    if not quiet:
        for p in paths:
            show_path(p)
            print()
    return {"n_paths": len(paths),
            "tags": [p.tag for p in paths],
            "weakest_kinds": sorted({p.weakest.kind for p in paths})}


def q5_identity(g, quiet=False):
    """The compound whose chemical identity was wrong, and had to be corrected."""
    rows = g.q("""MATCH (c:Compound)
                  WHERE c.is_dispute_case = true
                     OR c.identity_status = 'corrected_human_approved'
                  RETURN c.key AS key, coalesce(c.common_name, c.display_name) AS name,
                         c.nmpc_id AS nmpc, c.identity_status AS status,
                         c.identity_note AS note, c.inchikey AS inchikey,
                         c.pubchem_cid AS cid ORDER BY name""")
    if not quiet:
        for r in rows:
            print("  [%s] %s (%s)" % (r["status"], r["name"], r["nmpc"] or r["key"]))
            print(wrap("InChIKey %s | PubChem CID %s" % (r["inchikey"], r["cid"])))
            if r["note"]:
                print(wrap("note: %s" % r["note"]))
            n = g.q("""MATCH (c:Compound)-[:HAS_EVIDENCE]->(e:Evidence)
                       WHERE c.key=$k RETURN count(e) AS n""", {"k": r["key"]})[0]["n"]
            print(wrap("evidence rows attached: %s" % n))
            print()
    return {"keys": [r["key"] for r in rows]}


def q6_retired(g, quiet=False):
    """A link that was reviewed and retired - the paper tested a different molecule."""
    rows = g.q("""MATCH (c:Compound)-[:HAS_EVIDENCE]->(e:Evidence)
                       -[:EVIDENCE_FOR_TARGET]->(t:Target)
                  WHERE e.assessment = 'SUPERSEDED_CROSS'
                  RETURN c.key AS ck, t.key AS tk""")
    out = []
    for r in rows:
        card = g.check_link(r["ck"], r["tk"])
        out.append(card["tag"])
        if not quiet:
            show_card(card)
            print()
    return {"tags": out}


def q7_impact(g, quiet=False):
    """O: what else would fall over if this verified link turned out to be wrong.

    The retraction is simulated on a throwaway copy of the store; the committed
    store is never modified.
    """
    links = g.load_bearing_links(min_dependents=2)
    top = links[0] if links else None
    sim = None
    if top:
        sim = simulate_rejection(top["ckey"], top["tkey"], store=g.path)
    if not quiet:
        print(wrap("verified links that other leads depend on:", 2))
        for r in links[:6]:
            print(wrap("%-46s -> %-34s %2d lead(s)"
                       % (r["compound"][:46], r["target"][:34], r["n"])))
        if sim:
            print()
            print(wrap("what-if, on a throwaway copy of the store:", 2))
            print(wrap("%s -> %s was %s; mark it %s and:"
                       % (sim["compound"], sim["target"], sim["tag_before"],
                          sim["tag_after"])))
            for d in sim["unsupported"][:8]:
                print(wrap("hyp %-4s %-30s [UNSUPPORTED] %s"
                           % (d["hypothesis_id"], d["subject"][:30], d["why"]), 10))
            if len(sim["unsupported"]) > 8:
                print(wrap("... and %d more" % (len(sim["unsupported"]) - 8), 10))
            print(wrap(sim["headline"]))
            print(wrap("The committed store was copied, not modified."))
    return {"links": [(r["ckey"], r["tkey"], r["n"]) for r in links],
            "simulated": None if not sim else
                        {"link": [sim["compound_key"], sim["target_key"]],
                         "tag_before": sim["tag_before"],
                         "tag_after": sim["tag_after"],
                         "unsupported": len(sim["unsupported"])}}


DEMOS = [
    ("Q1", "Does Biochanin A inhibit MAO-B, and can you show me the paper?", q1_mao_b),
    ("Q2", "Is beta-amyrin's cannabinoid-receptor (CB1) mechanism settled, and does it "
           "reach pain?", q2_beta_amyrin),
    ("Q3", "Does genistein inhibit MAO-B?", q3_hypothesis_only),
    ("Q4", "What can Olax mannii treat, and how good is the weakest link in the chain?",
     q4_plant_to_disease),
    ("Q5", "Which compound had its chemical identity corrected?", q5_identity),
    ("Q6", "Is there evidence that (+/-)-catechin inhibits arginase?", q6_retired),
    ("Q7", "If a verified link turned out to be wrong, what else would fall over?",
     q7_impact),
]


def run_all(g, quiet=False):
    results = {}
    for qid, question, fn in DEMOS:
        if not quiet:
            print()
            hr()
            print("%s. %s" % (qid, question))
            hr()
        results[qid] = fn(g, quiet=quiet)
    return results
