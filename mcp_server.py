#!/usr/bin/env python3
"""MCP server: the evidence graph as tools an assistant can call.

    pip install -r requirements-mcp.txt
    python mcp_server.py                 # stdio transport
    python mcp_server.py --print-config  # config block with your paths filled in

Claude Desktop / any MCP client config:

    {"mcpServers": {"nigerian-evidence-graph": {
        "command": "python", "args": ["/abs/path/to/mcp_server.py"]}}}

Every tool returns the evidence status with the answer. The point of putting this
behind MCP is that an assistant cannot quietly turn a prediction into a fact: a
HYPOTHESIS result carries an explicit refusal string, and a VERIFIED result always
carries its citation.

Requires Python 3.10+, the same floor as the rest of the project.
"""
from __future__ import annotations

import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

if "--print-config" in sys.argv:
    import json
    print(json.dumps({"mcpServers": {"nigerian-evidence-graph": {
        "command": sys.executable,
        "args": [os.path.join(HERE, "mcp_server.py")]}}}, indent=2))
    sys.exit(0)

try:
    # MCP SDK 2.x. In 1.x the same class was called FastMCP.
    from mcp.server import MCPServer
except ImportError:                                     # pragma: no cover
    try:
        from mcp.server.fastmcp import FastMCP as MCPServer
    except ImportError:
        sys.exit("The MCP SDK is not installed. Run:\n"
                 "    pip install -r requirements-mcp.txt")

from evidence_graph import Graph                        # noqa: E402

mcp = MCPServer("nigerian-evidence-graph",
                instructions=("Evidence-tagged knowledge graph of Nigerian "
                              "medicinal-plant compounds. Never report a "
                              "HYPOTHESIS result as a finding."))

_LOCAL = threading.local()


def g():
    # Relate connections belong to the thread that opened them, and the server runs
    # each tool call on a worker thread, so every thread opens its own read-only one.
    if getattr(_LOCAL, "graph", None) is None:
        _LOCAL.graph = Graph(read_only=True)
    return _LOCAL.graph


NOTE = ("Tags: VERIFIED (a human signed off a primary source) | DISPUTED | REJECTED | "
        "INCONCLUSIVE | UNASSESSED | HYPOTHESIS (an untested prediction - never report "
        "it as a finding). A path is only as strong as its weakest hop.")


@mcp.tool()
def search(term: str) -> dict:
    """Find a plant, compound, target or disease by name, gene symbol or NMPC id."""
    return {"results": g().search(term), "note": NOTE}


@mcp.tool()
def check_link(compound: str, target: str) -> dict:
    """Does this compound act on this target? Returns the tag, the evidence rows,
    the citation, and the plant-to-disease path hop by hop."""
    card = g().check_link(compound, target)
    if card.get("error"):
        return card
    return {
        "compound": card["compound"]["name"], "target": card["target"]["name"],
        "status": card["tag"], "why": card["reason"],
        "safe_to_state_as_fact": card["asserted"],
        "refusal": card["refusal"],
        "citations": card["citations"],
        "evidence_rows": [{"evidence_id": e["evidence_id"], "status": e["assessment"],
                           "study_type": e["study_type"], "pmid": e["pmid"],
                           "finding": e["key_finding"]} for e in card["evidence"]],
        # With no compound-to-target link there is no chain to report: the template
        # path would only show a break and read as a weak lead.
        "paths": [] if card["tag"] is None else [
            {"chain": " -> ".join(p["labels"]), "status": p["tag"],
             "hops": [{"hop": h["kind"], "status": h["tag"], "why": h["reason"]}
                      for h in p["hops"]]} for p in card["paths"]],
        "dependent_leads": len(card["dependents"]),
        "note": NOTE,
    }


@mcp.tool()
def find_paths(start: str) -> dict:
    """Every plant -> compound -> target (-> disease) path through a node, each tagged
    by its weakest hop."""
    key = g().resolve(start)
    if not key:
        return {"error": "could not find %r in the graph" % start}
    paths = g().paths_from(key)
    return {"start": g().label_of(key), "count": len(paths),
            "paths": [{"chain": " -> ".join(p.labels), "status": p.tag,
                       "weakest_hop": {"hop": p.weakest.kind, "why": p.weakest.reason},
                       "safe_to_state_as_fact": p.tag == "VERIFIED"} for p in paths],
            "note": NOTE}


@mcp.tool()
def explain_hypothesis(hypothesis_id: int) -> dict:
    """Why was this lead proposed, and what is it standing on? Always flags that a
    hypothesis is not evidence."""
    return dict(g().explain_hypothesis(hypothesis_id), note=NOTE)


@mcp.tool()
def what_depends_on(compound: str, target: str) -> dict:
    """If this link turned out to be wrong, what else would lose its basis?"""
    ck = g().resolve(compound, "Compound")
    tk = g().resolve(target, "Target")
    if not ck or not tk:
        return {"error": "could not resolve the compound or the target"}
    hop = g().hop_compound_target(ck, tk)
    dep = g().dependents(ck, tk)
    return {"compound": g().label_of(ck), "target": g().label_of(tk),
            "status": hop.tag, "why": hop.reason,
            "dependent_lead_count": len(dep),
            "dependent_leads": [{"hypothesis_id": d["hypothesis_id"],
                                 "subject": d["subject"],
                                 "confidence": d["confidence"]} for d in dep],
            "consequence": ("%d proposed lead(s) are derived from this link and would "
                            "lose their basis if it were retracted." % len(dep))
                           if dep else "Nothing else depends on this link.",
            "note": NOTE}


@mcp.tool()
def simulate_retraction(compound: str, target: str) -> dict:
    """Retract this link on a throwaway copy of the store and report the fallout:
    which proposed leads become UNSUPPORTED. The committed store is not modified."""
    from evidence_graph.impact import simulate_rejection
    return dict(simulate_rejection(compound, target, store=g().path), note=NOTE)


@mcp.tool()
def load_bearing_links(min_dependents: int = 2) -> dict:
    """Which verified links carry the most weight - the ones worth double-checking."""
    return {"links": g().load_bearing_links(min_dependents), "note": NOTE}


@mcp.tool()
def graph_summary() -> dict:
    """What is in this graph, and what the tags mean."""
    c = g().counts()
    return {"nodes": c["nodes"], "relationships": c["edges"],
            "store": os.path.basename(g().path), "note": NOTE,
            "scope": ("A curated slice of a Nigerian medicinal-plant compound-target "
                      "database: compounds carrying a human sign-off decision, their "
                      "evidence, and the untested leads derived from them.")}


if __name__ == "__main__":
    mcp.run(transport="stdio")
