"""The clone-and-run promise, as tests.

Everything here must pass on a machine that has only done:

    pip install -r requirements.txt
    pip install -r requirements-dev.txt

No API key, no network, no database server.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from evidence_graph import Graph                      # noqa: E402
from evidence_graph import llm, questions             # noqa: E402


@pytest.fixture(scope="module")
def g():
    graph = Graph()
    yield graph
    graph.close()


def run(*args):
    env = dict(os.environ, PYTHONIOENCODING="")
    env.pop("RELATE_AGENT_LLM", None)
    return subprocess.run([sys.executable] + list(args), cwd=HERE, env=env,
                          capture_output=True, text=True, timeout=300)


def test_store_is_committed():
    assert os.path.isfile(os.path.join(HERE, "data", "nigerian_kg.rl"))


def test_demo_runs_offline():
    p = run("run_demo.py")
    assert p.returncode == 0, p.stderr
    assert "VERIFIED" in p.stdout and "HYPOTHESIS" in p.stdout
    assert "Traceback" not in p.stderr


def test_demo_answers_are_stable():
    p = run("run_demo.py", "--json")
    assert p.returncode == 0, p.stderr
    r = json.loads(p.stdout)
    assert r["Q1"]["tag"] == "VERIFIED" and "28069007" in r["Q1"]["pmids"]
    assert r["Q2"]["tag"] == "DISPUTED"
    assert r["Q3"]["tag"] == "HYPOTHESIS" and r["Q3"]["refused"] is True
    # one signed disease edge, so exactly one Olax path is asserted end to end
    assert sorted(r["Q4"]["tags"]) == ["UNASSESSED", "UNASSESSED", "VERIFIED"]
    assert r["Q6"]["tags"] == ["REJECTED"]
    assert max(n for _, _, n in r["Q7"]["links"]) == 26


def test_verify_passes():
    p = run("verify.py")
    assert p.returncode == 0, p.stdout + p.stderr


def test_greek_letters_survive_this_console():
    """NF-kappa-B must print on a Windows console without an encoding crash."""
    p = run("-c", "import sys; sys.path.insert(0, '.');"
                  "from evidence_graph import report; report.enable_utf8();"
                  "print('NF-\\u03baB  \\u00b1  \\u2192')")
    assert p.returncode == 0, p.stderr
    assert "NF-" in p.stdout


def test_no_verified_claim_without_a_citation(g):
    bad = g.q("""MATCH (e:Evidence)-[:EVIDENCE_FOR_TARGET]->(:Target)
                 WHERE e.assessment = 'VERIFIED'
                 AND (e.pmid IS NULL OR e.verified_by IS NULL)
                 RETURN e.evidence_id AS id""")
    assert not bad, bad


def test_hypotheses_are_never_asserted(g):
    card = g.check_link("candidate_pool:1045", "target:144")   # genistein -> MAO-B
    assert card["tag"] == "HYPOTHESIS"
    assert card["asserted"] is False
    assert card["refusal"]


def test_a_path_is_only_as_strong_as_its_weakest_hop(g):
    paths = [p for p in g.paths_from("species:1") if len(p.labels) == 4]
    assert paths
    from evidence_graph import STRENGTH
    for p in paths:
        assert p.tag == p.weakest.tag
        assert STRENGTH[p.tag] == min(STRENGTH[h.tag] for h in p.hops)
        assert (p.as_dict()["asserted"]
                == all(h.tag == "VERIFIED" for h in p.hops))


def test_free_text_mode_is_off_by_default():
    assert llm.enabled() is False


def test_free_text_guard_refuses_writes_and_prose():
    assert llm.guard("MATCH (n) RETURN n") is None
    assert llm.guard("DELETE (n)")
    assert llm.guard("I'm sorry, I can't help with that")
    assert llm.guard("MATCH (n) DETACH DELETE n")


def test_browser_bundle_matches_the_python_tags(g):
    path = os.path.join(HERE, "web", "wasm", "bundle.json")
    b = json.load(open(path))
    for key, link in b["links"].items():
        ck, tk = key.split("|")
        assert g.hop_compound_target(ck, tk).tag == link["tag"], key


def test_browser_bundle_replays_into_a_real_engine():
    import relate
    b = json.load(open(os.path.join(HERE, "web", "wasm", "bundle.json")))
    conn = relate.connect(":memory:")
    try:
        for cypher, params in b["statements"]:
            conn.execute(cypher, params)
        n = list(conn.execute("MATCH (n) RETURN count(n) AS c"))[0]["c"]
        e = list(conn.execute("MATCH ()-[r]->() RETURN count(r) AS c"))[0]["c"]
    finally:
        conn.close()
    assert n == sum(b["node_counts"].values())
    assert e == sum(b["edge_counts"].values())


def test_demo_questions_all_answer(g):
    res = questions.run_all(g, quiet=True)
    assert len(res) == len(questions.DEMOS)
