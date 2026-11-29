"""EXPERIMENTAL free-text mode: plain English -> one read-only Cypher query.

Off unless RELATE_AGENT_LLM=1. Disabled outright on any public deployment
(set RELATE_PUBLIC=1).

A language model can write a query that answers a different question than the one
asked - we have seen it happen with operator precedence in a WHERE clause - so every
answer is reconciled: each evidence row the query returned is re-read straight from
the store and its true assessment reported. Trust the reconciliation line, not the
query.
"""
from __future__ import annotations

import json
import os
import textwrap

SCHEMA_DOC = """
Nodes and properties:
  (:Compound  {key, display_name, common_name, nmpc_id, inchikey, smiles, pubchem_cid,
               role, identity_status, is_dispute_case})
  (:Species   {key, name, family, in_main_species_table})
  (:Target    {key, target_id, name, gene_symbol, uniprot_id})
  (:Disease   {key, name, category})
  (:Evidence  {key, evidence_id, assessment, assessment_own, superseded_by, direction,
               study_type, pmid, citation_full, key_finding, verified_by,
               verification_date, signoff_primary, signoff_followup, ft_curation_tier,
               human_verified BOOLEAN - write  e.human_verified = true,  not = 1})
  (:Claim     {key, claim_id, current_synthesis, evidence_count,
               contradicting_evidence_count, weighted_support_pct})
  (:Hypothesis{key, hypothesis_id, pattern_type, confidence_score, status,
               via_anchors, dwpc_score, is_tested})
Relationships:
  (Compound)-[:ISOLATED_FROM {provenance, plant_part, region_country, raw_name}]->(Species)
     region_country is set only on hand-curated rows; every Species in this store comes
     from the Nigerian medicinal-plant database, so do not filter on country to find
     Nigerian plants.
  (Compound)-[:HAS_EVIDENCE]->(Evidence)-[:EVIDENCE_FOR_TARGET {direction}]->(Target)
  (Evidence)-[:EVIDENCE_FOR_SPECIES]->(Species)
  (Evidence)-[:SUPPORTS|CONTRADICTS|SUPERSEDES]->(Evidence)
  (Compound)-[:HAS_CLAIM]->(Claim)-[:CLAIM_ABOUT_TARGET]->(Target)
  (Claim)-[:SUPPORTED_BY]->(Evidence)
  (Target)-[:RELEVANT_TO_DISEASE {sourced, source_evidence_id}]->(Disease)
  (Compound)-[:SUBJECT_OF]->(Hypothesis)-[:PREDICTS_TARGET]->(Target)
  (Hypothesis)-[:DERIVED_FROM_ANCHOR]->(Compound)
Notes: Evidence.assessment is VERIFIED, REJECTED, SUPERSEDED_CROSS, AWAITING_SIGNOFF,
PREDICTION, SECONDARY_ONLY, INCONCLUSIVE or UNASSESSED. PREDICTION rows are machine
similarity transfers with no PMID and are never evidence of a finding. Only
status='proposed' Hypothesis nodes are in the store. A Hypothesis is never evidence.
"""

BANNED = ("create ", "delete ", "merge ", "set ", "remove ", "drop ", "detach ")
STARTS = ("match", "optional match", "with", "unwind", "return", "call")

_TRANSLATOR = None


def set_translator(fn):
    """Inject a question -> Cypher callable. Used by tests and other backends."""
    global _TRANSLATOR
    _TRANSLATOR = fn


def enabled():
    if os.environ.get("RELATE_PUBLIC") == "1":
        return False
    return os.environ.get("RELATE_AGENT_LLM") == "1"


def _anthropic_translator(question):
    import anthropic
    client = anthropic.Anthropic()
    model = os.environ.get("RELATE_AGENT_MODEL", "claude-sonnet-4-5")
    msg = client.messages.create(
        model=model, max_tokens=800,
        system=("Translate the question into ONE read-only Cypher query against the "
                "schema below. Return only the query, no prose, no code fence.\n"
                + SCHEMA_DOC),
        messages=[{"role": "user", "content": question}])
    return msg.content[0].text


def clean_cypher(text):
    c = (text or "").strip().strip("`").strip()
    if c.lower().startswith("cypher"):
        c = c[6:].strip()
    return c


def guard(cypher):
    """Return None if the text is safe to run, else the reason it is not."""
    if not cypher.lower().lstrip().startswith(STARTS):
        return "the model did not return a Cypher query"
    if any(b in cypher.lower() for b in BANNED):
        return "the query contains a write verb"
    return None


def reconcile(graph, rows):
    """Re-read every evidence row the answer returned, straight from the store."""
    ids = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        for k, v in r.items():
            if "evidence_id" in k and isinstance(v, int):
                ids.append(v)
    if not ids:
        return {"checked": 0, "counts": {}, "all_verified": None}
    counts = {}
    for i in sorted(set(ids)):
        hit = graph.q("MATCH (e:Evidence {evidence_id:$i}) RETURN e.assessment AS a",
                      {"i": i})
        if hit:
            counts[hit[0]["a"]] = counts.get(hit[0]["a"], 0) + 1
    return {"checked": sum(counts.values()), "counts": counts,
            "all_verified": set(counts) == {"VERIFIED"}}


def ask(graph, question, translator=None, echo=True):
    """Translate, guard, run, reconcile. Returns a result dict; never raises."""
    fn = translator or _TRANSLATOR or _anthropic_translator
    try:
        cypher = clean_cypher(fn(question))
    except Exception as exc:
        return {"error": "translation failed: %s: %s" % (type(exc).__name__, exc)}
    bad = guard(cypher)
    if bad:
        if echo:
            print("refusing to run - %s:" % bad)
            print(textwrap.indent(cypher[:400], "  "))
        return {"refused": bad, "cypher": cypher}
    try:
        rows = graph.q(cypher)
    except Exception as exc:
        return {"error": "query failed: %s" % exc, "cypher": cypher}
    rec = reconcile(graph, rows)
    out = {"cypher": cypher, "rows": rows, "reconciliation": rec,
           "hypothesis_warning": any("hypothesis" in str(r).lower() for r in rows)}
    if echo:
        print("Cypher:\n" + textwrap.indent(cypher, "  "))
        print("\n%d row(s):" % len(rows))
        for r in rows[:50]:
            print("  " + json.dumps(r, default=str))
        if rec["checked"]:
            print("\n  independent re-read of the %d evidence row(s) in this answer: %s"
                  % (rec["checked"],
                     ", ".join("%s %d" % kv for kv in sorted(rec["counts"].items()))))
            if not rec["all_verified"]:
                print("  WARNING: not every row above is human-signed. Only rows "
                      "marked VERIFIED carry a sign-off; the rest are not findings.")
        if out["hypothesis_warning"]:
            print("  REFUSAL: rows backed only by a Hypothesis node are untested "
                  "predictions and are not stated as fact.")
    return out
