#!/usr/bin/env python3
"""Check every factual claim this repository makes about itself.

    python verify.py          # table of checks, exits non-zero on any failure
    python verify.py --quiet  # only failures

Each CLAIM below is a sentence that appears in README.md or in the interface. If the
build drifts, the claim fails here rather than being quietly wrong in front of a
judge. Numbers are written out literally on purpose: a check that recomputes a number
and compares it to itself proves nothing.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from evidence_graph import Graph, STRENGTH          # noqa: E402
from evidence_graph import llm, questions, report   # noqa: E402
from evidence_graph.impact import simulate_rejection  # noqa: E402
from evidence_graph.cypher_paths import disagreements, weakest_hop_paths  # noqa: E402
from evidence_graph.disease_signoffs import load as load_disease_signoffs  # noqa: E402

EXPECTED_NODES = {"Compound": 101, "Species": 76, "Target": 75, "Disease": 3,
                  "Evidence": 156, "Claim": 7, "Hypothesis": 106}
EXPECTED_TOTAL_NODES = 524
EXPECTED_TOTAL_EDGES = 779
EXPECTED_VERIFIED_EVIDENCE = 28      # 27 human-signed rows + 1 inherited by supersession
EXPECTED_HUMAN_SIGNED = 27
EXPECTED_ANCHORS = 26
EXPECTED_PROPOSED_HYPOTHESES = 106
EXPECTED_PATHS = 257
EXPECTED_ASSERTED_PATHS = 1
AFZELIN, NFKB = "compounds:2", "target:1"
EXPECTED_AFZELIN_DEPENDENTS = 26
REJECTED_COMPOUNDS = ("candidate_pool:77", "candidate_pool:78")

RESULTS = []


def check(claim, fn):
    try:
        ok, detail = fn()
    except Exception as exc:
        ok, detail = False, "%s: %s" % (type(exc).__name__, exc)
    RESULTS.append((bool(ok), claim, detail))
    return ok


def main(argv):
    report.enable_utf8()
    quiet = "--quiet" in argv
    g = Graph()
    try:
        run_checks(g)
    finally:
        g.close()
    failed = [r for r in RESULTS if not r[0]]
    for ok, claim, detail in RESULTS:
        if quiet and ok:
            continue
        print("Claim: %s" % claim)
        print("   %s %s" % ("\u2713" if ok else "\u2717", detail or "checked"))
    print("\n%d claims checked, %d held, %d failed"
          % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
    return 1 if failed else 0


def run_checks(g):
    c = g.counts()

    check("python 3.9 or newer",
          lambda: (sys.version_info >= (3, 9), "running %d.%d" % sys.version_info[:2]))

    check("the store is a single committed file",
          lambda: (os.path.isfile(g.path),
                   "%s, %.0f KB" % (os.path.basename(g.path),
                                    os.path.getsize(g.path) / 1024)))

    check("the graph holds %d nodes and %d relationships"
          % (EXPECTED_TOTAL_NODES, EXPECTED_TOTAL_EDGES),
          lambda: (c["total_nodes"] == EXPECTED_TOTAL_NODES
                   and c["total_edges"] == EXPECTED_TOTAL_EDGES,
                   "%d nodes, %d relationships" % (c["total_nodes"], c["total_edges"])))

    check("node counts by type match the published table",
          lambda: (c["nodes"] == EXPECTED_NODES, json.dumps(c["nodes"], sort_keys=True)))

    check("the store matches the exported subgraph manifest", manifest_parity(g))

    check("%d compounds carry a human sign-off decision" % EXPECTED_ANCHORS,
          lambda: (count(g, "MATCH (c:Compound) WHERE c.role='anchor' RETURN count(c) AS c")
                   == EXPECTED_ANCHORS, "role='anchor'"))

    check("%d evidence rows are human-signed" % EXPECTED_HUMAN_SIGNED,
          lambda: (count(g, "MATCH (e:Evidence) WHERE e.human_verified = true "
                            "RETURN count(e) AS c") == EXPECTED_HUMAN_SIGNED,
                   "human_verified = true"))

    check("%d evidence rows assess as VERIFIED (signed, plus supersession inheritance)"
          % EXPECTED_VERIFIED_EVIDENCE,
          lambda: (count(g, "MATCH (e:Evidence) WHERE e.assessment='VERIFIED' "
                            "RETURN count(e) AS c") == EXPECTED_VERIFIED_EVIDENCE,
                   "assessment='VERIFIED'"))

    check("no VERIFIED compound-to-target row exists without a PMID and a named signer",
          no_unsourced_verified(g))

    check("the only signed rows without a PMID are the two curated isolation rows",
          isolation_rows_disclosed(g))

    check("a VERIFIED row is never inherited across a different compound or target",
          supersession_is_same_link(g))

    check("computational predictions never carry a PMID",
          lambda: (count(g, "MATCH (e:Evidence) WHERE e.assessment='PREDICTION' "
                            "AND e.pmid IS NOT NULL RETURN count(e) AS c") == 0,
                   "PREDICTION rows with a pmid: 0"))

    check("only proposed hypotheses are in the store (%d of them)"
          % EXPECTED_PROPOSED_HYPOTHESES,
          lambda: (count(g, "MATCH (h:Hypothesis) WHERE h.status='proposed' "
                            "RETURN count(h) AS c") == EXPECTED_PROPOSED_HYPOTHESES
                   and count(g, "MATCH (h:Hypothesis) RETURN count(h) AS c")
                   == EXPECTED_PROPOSED_HYPOTHESES, "status='proposed'"))

    check("no hypothesis is built on a rejected compound", no_rejected_basis(g))

    check("every plant-to-disease path through an unsigned disease edge is capped "
          "at UNASSESSED, and only signed-off disease edges read VERIFIED",
          disease_paths_capped(g))

    check("the weakest-hop Cypher query tags all %d paths from a plant exactly as "
          "the Python rules do, and exactly %d of them is all-VERIFIED: Olax mannii "
          "-> Afzelin -> NF-kB -> chronic myelogenous leukemia"
          % (EXPECTED_PATHS, EXPECTED_ASSERTED_PATHS), cypher_weakest_hop(g))

    check("this build runs on %s" % platform.platform(terse=True),
          lambda: (True, "%s %s, python %s"
                   % (platform.system(), platform.machine(),
                      platform.python_version())))

    check("the demo runs with no API key and no network", demo_answers(g))

    check("a four-step plant-to-disease path is built and tagged in well under a second",
          four_step_timing(g))

    check("the disputed case shows both sides, not a verdict", disputed_both_sides(g))

    check("adding a signed row flips a link from grey dashed to green, on a copy",
          add_evidence_flip())

    check("retracting the most load-bearing link leaves 26 leads UNSUPPORTED",
          error_spread(g))

    check("the MCP server answers with the evidence status attached", mcp_response())

    check("Biochanin A -> MAO-B is VERIFIED and cites PMID 28069007",
          lambda: (questions.q1_mao_b(g, quiet=True)["tag"] == "VERIFIED"
                   and "28069007" in questions.q1_mao_b(g, quiet=True)["pmids"], ""))

    check("beta-amyrin -> CB1 is DISPUTED, 2 supporting and 1 refuting",
          lambda: (lambda r: (r["tag"] == "DISPUTED" and r["supporting"] == 2
                              and r["refuting"] == 1,
                              "supporting %d, refuting %d" % (r["supporting"],
                                                              r["refuting"])))(
              questions.q2_beta_amyrin(g, quiet=True)))

    check("genistein -> MAO-B is refused as a HYPOTHESIS",
          lambda: (lambda r: (r["tag"] == "HYPOTHESIS" and r["refused"],
                              "hypothesis %s" % r["hypothesis_ids"]))(
              questions.q3_hypothesis_only(g, quiet=True)))

    check("the retired racemate link reads REJECTED, not verified",
          lambda: (questions.q6_retired(g, quiet=True)["tags"] == ["REJECTED"], ""))

    check("%d proposed leads depend on Afzelin -> NF-\u03baB" % EXPECTED_AFZELIN_DEPENDENTS,
          lambda: (len(g.dependents(AFZELIN, NFKB)) == EXPECTED_AFZELIN_DEPENDENTS,
                   "%d dependents" % len(g.dependents(AFZELIN, NFKB))))

    check("free-text mode is off unless it is switched on",
          lambda: (not llm.enabled() or os.environ.get("RELATE_AGENT_LLM") == "1",
                   "RELATE_AGENT_LLM=%s" % os.environ.get("RELATE_AGENT_LLM", "unset")))

    check("free-text mode refuses writes and non-queries",
          lambda: (llm.guard("DELETE (n)") and llm.guard("I cannot do that")
                   and llm.guard("MATCH (n) RETURN n") is None, ""))

    check("the browser bundle tags agree with the Python rules", bundle_parity(g))

    check("the web interface answers on a local port", web_smoke())

    check("the private source database is not in the repository",
          lambda: (not any(f.endswith(".db") for _, _, fs in os.walk(HERE) for f in fs),
                   "no .db files"))

    check("no stale GitHub account name is left anywhere in the repository",
          no_wrong_account())

    check("the CI badge points at this repository's real workflow file", badge_target())

    check("the figure at the top of the README matches the current store",
          figure_is_current(g))

    check("every screenshot the README and Devpost notes reference exists",
          screenshots_present())


GITHUB_ACCOUNT = "adeyinkadd"
# Split so the literal never appears in this file and the scan cannot match itself.
_STALE = "David" + "ade1"
WRONG_ACCOUNTS = (_STALE, _STALE.lower())
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", "vendor"}


def repo_text_files():
    for root, dirs, files in os.walk(HERE):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith((".py", ".md", ".yml", ".yaml", ".html", ".js", ".css",
                           ".txt", ".json", ".cfg", ".toml")):
                yield os.path.join(root, f)


def no_wrong_account():
    """A wrong account name in a badge or clone command 404s for every visitor."""
    def fn():
        hits = []
        for path in repo_text_files():
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for wrong in WRONG_ACCOUNTS:
                if wrong in text:
                    hits.append(os.path.relpath(path, HERE))
        return (not hits,
                "every GitHub reference names %s" % GITHUB_ACCOUNT if not hits
                else "stale account name in: %s" % ", ".join(sorted(set(hits))))
    return fn


def badge_target():
    """The badge must name this account and a workflow file that actually exists."""
    import re
    def fn():
        readme = open(os.path.join(HERE, "README.md"), encoding="utf-8").read()
        m = re.search(r"https://github\.com/([\w.-]+)/([\w.-]+)/actions/workflows/"
                      r"([\w.-]+)/badge\.svg", readme)
        if not m:
            return False, "no CI badge found in README.md"
        owner, repo, workflow = m.groups()
        wf = os.path.join(HERE, ".github", "workflows", workflow)
        return (owner == GITHUB_ACCOUNT and os.path.isfile(wf),
                "%s/%s -> .github/workflows/%s%s"
                % (owner, repo, workflow,
                   "" if os.path.isfile(wf) else "  (MISSING)"))
    return fn


SHOTS = ("01_wasm_page.png", "02_verified_with_pmid.png", "03_hypothesis_refusal.png",
         "04_retraction_26_leads.png", "05_one_file.png", "06_refusal_console.png",
         "graph_view.svg")


def figure_is_current(g):
    """A figure showing stale counts is a wrong claim in the most visible place."""
    import re
    def fn():
        path = os.path.join(HERE, "docs", "screenshots", "graph_view.svg")
        if not os.path.isfile(path):
            return False, "docs/screenshots/graph_view.svg is missing"
        svg = open(path, encoding="utf-8").read()
        m = re.search(r"(\d+) nodes, (\d+) relationships", svg)
        if not m:
            return False, "the figure does not state its node and edge counts"
        c = g.counts()
        ok = (int(m.group(1)) == c["total_nodes"]
              and int(m.group(2)) == c["total_edges"])
        tags = {t for t in ("VERIFIED", "DISPUTED", "REJECTED", "HYPOTHESIS")
                if ">%s<" % t in svg}
        return (ok and len(tags) == 4,
                "figure says %s nodes / %s relationships, store has %d / %d; shows %s"
                % (m.group(1), m.group(2), c["total_nodes"], c["total_edges"],
                   ", ".join(sorted(tags))))
    return fn


def screenshots_present():
    def fn():
        d = os.path.join(HERE, "docs", "screenshots")
        missing = [s for s in SHOTS if not os.path.isfile(os.path.join(d, s))]
        return (not missing,
                "%d assets in docs/screenshots/" % len(SHOTS) if not missing
                else "missing: %s" % ", ".join(missing))
    return fn


def count(g, cypher):
    return g.q(cypher)[0]["c"]


def manifest_parity(g):
    def fn():
        mf = json.load(open(os.path.join(HERE, "data", "subgraph.json")))["manifest"]
        c = g.counts()
        return (c["nodes"] == mf["node_counts"] and c["edges"] == mf["edge_counts"],
                "source: %s" % mf["source_artifact_version"])
    return fn


def no_unsourced_verified(g):
    def fn():
        bad = g.q("""MATCH (e:Evidence)-[:EVIDENCE_FOR_TARGET]->(:Target)
                     WHERE e.assessment = 'VERIFIED'
                     AND (e.pmid IS NULL OR e.citation_full IS NULL
                          OR e.verified_by IS NULL)
                     RETURN e.evidence_id AS id""")
        return (not bad, "offending rows: %s" % ([b["id"] for b in bad] or "none"))
    return fn


def isolation_rows_disclosed(g):
    """ev5 and ev6 are signed-off isolation records with no PMID - a disclosed gap.
    If a third such row appears, this check fails so it cannot pass unnoticed."""
    def fn():
        rows = g.q("""MATCH (e:Evidence) WHERE e.assessment = 'VERIFIED'
                      AND e.pmid IS NULL RETURN e.evidence_id AS id""")
        ids = sorted(r["id"] for r in rows)
        return (ids == [5, 6],
                "ev%s - plant-occurrence rows signed by the curation pass, "
                "no primary paper attached" % ids)
    return fn


def supersession_is_same_link(g):
    def fn():
        rows = g.q("""
            MATCH (c1:Compound)-[:HAS_EVIDENCE]->(a:Evidence)-[:EVIDENCE_FOR_TARGET]->(t1:Target)
            WHERE a.assessment = 'VERIFIED' AND a.human_verified IS NULL
            RETURN a.evidence_id AS id, c1.key AS c, t1.key AS t""")
        bad = []
        for r in rows:
            sup = g.q("""MATCH (c2:Compound)-[:HAS_EVIDENCE]->(b:Evidence)
                              -[:EVIDENCE_FOR_TARGET]->(t2:Target)
                         WHERE b.supersedes_evidence_id = $i
                         RETURN c2.key AS c, t2.key AS t""", {"i": r["id"]})
            for s in sup:
                if (s["c"], s["t"]) != (r["c"], r["t"]):
                    bad.append(r["id"])
        cross = count(g, "MATCH (e:Evidence) WHERE e.assessment='SUPERSEDED_CROSS' "
                         "RETURN count(e) AS c")
        return (not bad, "cross-link supersessions held back: %d" % cross)
    return fn


def no_rejected_basis(g):
    def fn():
        n = 0
        for k in REJECTED_COMPOUNDS:
            n += count(g, "MATCH (h:Hypothesis)-[:DERIVED_FROM_ANCHOR]->(c:Compound) "
                          "WHERE c.key = '%s' RETURN count(h) AS c" % k)
            n += count(g, "MATCH (c:Compound)-[:SUBJECT_OF]->(h:Hypothesis) "
                          "WHERE c.key = '%s' RETURN count(h) AS c" % k)
        return (n == 0, "hypotheses touching a rejected compound: %d" % n)
    return fn


def cypher_weakest_hop(g):
    def fn():
        rows = weakest_hop_paths(g)
        bad = disagreements(g, rows)
        asserted = [r for r in rows if r["asserted"]]
        ok = (len(rows) == EXPECTED_PATHS and not bad
              and len(asserted) == EXPECTED_ASSERTED_PATHS
              and all(r["plant"] == "Olax mannii" and r["target"] == "NF-kB"
                      and r["disease"] == "chronic myelogenous leukemia"
                      for r in asserted))
        return ok, ("%d paths, every hop and path tag agrees, %d asserted"
                    % (len(rows), len(asserted)) if ok
                    else "%d paths, disagreements: %s" % (len(rows), bad[:3]))
    return fn


def disease_paths_capped(g):
    def fn():
        unsourced = count(g, "MATCH ()-[r:RELEVANT_TO_DISEASE]->() WHERE r.sourced = 0 "
                             "RETURN count(r) AS c")
        signed = count(g, "MATCH ()-[r:RELEVANT_TO_DISEASE]->() "
                          "WHERE r.signed_pmid IS NOT NULL AND r.signed_by IS NOT NULL "
                          "RETURN count(r) AS c")
        tags = set()
        for s in g.list_nodes("Species"):
            for p in g.paths_from(s["key"]):
                if len(p.labels) == 4 and p.hops[-1].tag != "VERIFIED":
                    tags.add(p.tag)
        return (tags <= {"UNASSESSED"} and unsourced == 3
                and signed == len(load_disease_signoffs()),
                "%d unsourced disease edges, %d signed off; paths through an unsigned "
                "disease edge: %s" % (unsourced, signed, sorted(tags) or "none"))
    return fn


def four_step_timing(g):
    def fn():
        t0 = time.perf_counter()
        paths = [p for p in g.paths_from("species:1") if len(p.labels) == 4]
        ms = (time.perf_counter() - t0) * 1000
        return (paths and ms < 1000,
                "%d path(s) in %.0f ms, e.g. %s [%s]"
                % (len(paths), ms, " -> ".join(paths[0].labels), paths[0].tag))
    return fn


def disputed_both_sides(g):
    def fn():
        hop = g.hop_compound_target("compounds:1", "target:3")
        signed = [e for e in hop.evidence if e["assessment"] == "VERIFIED"]
        sup = [e for e in signed if (e["direction"] or "") != "refutes"]
        ref = [e for e in signed if (e["direction"] or "") == "refutes"]
        return (hop.tag == "DISPUTED" and sup and ref,
                "DISPUTED: %d supporting (PMIDs %s), %d refuting (PMID %s)"
                % (len(sup), ", ".join(e["pmid"] for e in sup), len(ref),
                   ", ".join(e["pmid"] for e in ref)))
    return fn


def add_evidence_flip():
    def fn():
        import add_evidence
        demo = add_evidence.THROWAWAY
        adds = add_evidence.ADDITIONS
        for f in (demo, adds):
            if os.path.exists(f):
                os.remove(f)
        p = subprocess.run(
            [sys.executable, "add_evidence.py",
             "--compound", "candidate_pool:1045", "--target", "target:144",
             "--pmid", "0000000", "--finding", "verification probe, not a real row",
             "--signed-by", "verify.py"],
            cwd=HERE, capture_output=True, text=True, timeout=180)
        out = p.stdout
        committed = Graph()
        try:
            untouched = committed.hop_compound_target("candidate_pool:1045",
                                                      "target:144").tag
        finally:
            committed.close()
        for f in (demo, adds):
            if os.path.exists(f):
                os.remove(f)
        ok = ("HYPOTHESIS (grey dashed) to VERIFIED (green solid)" in out
              and untouched == "HYPOTHESIS" and p.returncode == 0)
        return (ok, "grey dashed -> green on the copy; committed store still %s"
                % untouched)
    return fn


def error_spread(g):
    def fn():
        sim = simulate_rejection(AFZELIN, NFKB, store=g.path)
        return (sim["tag_before"] == "VERIFIED" and sim["tag_after"] == "REJECTED"
                and len(sim["unsupported"]) == EXPECTED_AFZELIN_DEPENDENTS
                and sim["store_was_copied"],
                "%s -> %s retracted on a throwaway copy: %d leads UNSUPPORTED"
                % (sim["compound"][:28], sim["target"], len(sim["unsupported"])))
    return fn


def mcp_response():
    def fn():
        try:
            import asyncio
            import mcp_server
        except SystemExit:
            return True, "MCP SDK not installed - skipped (pip install -r requirements-mcp.txt)"
        except ImportError:
            return True, "MCP SDK not installed - skipped"
        res = asyncio.run(mcp_server.mcp.call_tool(
            "check_link", {"compound": "candidate_pool:1045",
                           "target": "Monoamine oxidase B"}))
        text = json.dumps(getattr(res, "content", res), default=str)
        return ("HYPOTHESIS" in text and "refusal" in text
                and "safe_to_state_as_fact" in text,
                "check_link returned HYPOTHESIS with a refusal and "
                "safe_to_state_as_fact=false")
    return fn


def demo_answers(g):
    def fn():
        res = questions.run_all(g, quiet=True)
        return (len(res) == len(questions.DEMOS),
                "%d questions answered offline" % len(res))
    return fn


def bundle_parity(g):
    def fn():
        path = os.path.join(HERE, "web", "wasm", "bundle.json")
        if not os.path.exists(path):
            return False, "bundle.json missing - run tools/make_browser_bundle.py"
        b = json.load(open(path))
        bad = []
        for key, link in b["links"].items():
            ck, tk = key.split("|")
            if g.hop_compound_target(ck, tk).tag != link["tag"]:
                bad.append(key)
        same_strength = all(STRENGTH[k] == v for k, v in b["strength"].items())
        return (not bad and same_strength,
                "%d tagged links agree" % len(b["links"]) if not bad
                else "disagreements: %s" % bad[:5])
    return fn


def web_smoke():
    def fn():
        import serve
        from http.server import HTTPServer
        serve._STORE = None
        srv = HTTPServer(("127.0.0.1", 0), serve.Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = "http://127.0.0.1:%d" % srv.server_address[1]
            meta = json.load(urllib.request.urlopen(base + "/api/meta", timeout=10))
            card = json.load(urllib.request.urlopen(
                base + "/api/check?compound=candidate_pool:166&target=target:144",
                timeout=10))
            ok = (meta["counts"]["total_nodes"] == EXPECTED_TOTAL_NODES
                  and card["tag"] == "VERIFIED" and card["citations"])
            return ok, "/api/meta and /api/check answered"
        finally:
            srv.shutdown()
            srv.server_close()
    return fn


if __name__ == "__main__":
    sys.exit(main(sys.argv))
