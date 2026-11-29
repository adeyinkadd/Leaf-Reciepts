"""Plain-text rendering of tagged answers. Windows-safe output."""
from __future__ import annotations

import sys
import textwrap

from .core import STRENGTH, TAG_STYLE

# how each tag reads in the graph view, for prose that has to match the picture
TAG_COLOUR_WORD = {"VERIFIED": "green solid", "DISPUTED": "amber",
                   "REJECTED": "red", "INCONCLUSIVE": "purple",
                   "UNASSESSED": "light grey", "HYPOTHESIS": "grey dashed",
                   None: "no edge drawn"}


def tag_phrase(tag):
    return "%s (%s)" % (tag or "NO LINK", TAG_COLOUR_WORD.get(tag, "?"))

W = 94


def enable_utf8():
    """Make stdout UTF-8 everywhere, so 'NF-\u03baB' prints on a Windows console."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def hr(ch="-"):
    print(ch * W)


def wrap(s, indent=6):
    return textwrap.fill(str(s), width=W, initial_indent=" " * indent,
                         subsequent_indent=" " * indent)


def cite_line(e, indent=6):
    pmid = e.get("pmid")
    text = e.get("citation") or e.get("citation_full") or ""
    if pmid:
        return wrap("citation: PMID %s - %s" % (pmid, text), indent)
    return wrap("citation: %s" % text, indent)


def show_hop(hop, label=None, graph=None):
    if label is None and graph is not None:
        label = "%s -> %s" % (graph.label_of(hop.src), graph.label_of(hop.dst))
    print("  [%s] %s" % (hop.tag or "NO LINK", label or ""))
    print(wrap(hop.reason))
    for e in hop.citations:
        print(cite_line(e))
        if e.get("key_finding"):
            print(wrap("finding: %s" % e["key_finding"]))
    for d in hop.detail:
        print(wrap(d))
    if hop.tag == "DISPUTED":
        for e in hop.evidence:
            if e["assessment"] == "VERIFIED":
                arrow = "REFUTES " if (e["direction"] or "") == "refutes" else "supports"
                print(wrap("%s | %s | PMID %s - %s"
                           % (arrow, e["study_type"], e["pmid"],
                              e["key_finding"] or e["citation"])))
    if hop.tag == "HYPOTHESIS":
        for h in hop.hypotheses:
            print(wrap("hypothesis %s: %s, confidence %s, derived from anchor %s, "
                       "status %s" % (h["hypothesis_id"], h["pattern_type"],
                                      h["confidence"], h["via_anchors"] or "n/a",
                                      h["status"])))
        print(wrap("REFUSAL: this is a prediction, not a finding. "
                   "It is not stated as fact."))


def show_path(path):
    print("  [%s] %s" % (path.tag, "  ->  ".join(path.labels)))
    for h in path.hops:
        print(wrap("%-18s %-12s %s" % (h.kind, h.tag, h.reason)))
        for e in h.citations:
            print(cite_line(e, 10))
    if path.tag == "VERIFIED":
        print(wrap("every hop VERIFIED - this path is asserted."))
    else:
        w = path.weakest
        print(wrap("NOT ASSERTED: weakest hop is %s (%s: %s)."
                   % (w.tag, w.kind, w.reason)))


def show_card(card):
    """F: the claim-checker card, as text."""
    if card.get("error"):
        print("  " + card["error"])
        return
    print("  %s  ->  %s" % (card["compound"]["name"], card["target"]["name"]))
    print("  [%s] %s" % (card["tag"] or "NO LINK", card["reason"]))
    for e in card["citations"]:
        print(cite_line(e))
        if e.get("key_finding"):
            print(wrap("finding: %s" % e["key_finding"]))
    for d in card["detail"]:
        print(wrap(d))
    if card.get("refusal"):
        print(wrap("REFUSAL: %s" % card["refusal"]))
    if card["evidence"]:
        print(wrap("evidence rows on this link:", 2))
        for e in card["evidence"]:
            print(wrap("ev%-5s %-16s %-12s PMID %-10s %s"
                       % (e["evidence_id"], e["assessment"], e["study_type"] or "-",
                          e["pmid"] or "-", (e["key_finding"] or "")[:60])))
    print(wrap("paths through this link:", 2))
    for p in card["paths"]:
        print(wrap("[%s] %s" % (p["tag"], "  ->  ".join(p["labels"]))))
        for h in p["hops"]:
            print(wrap("%-18s %-12s %s" % (h["kind"], h["tag"], h["reason"]), 10))
    if card["dependents"]:
        print(wrap("%d proposed lead(s) depend on this link: %s"
                   % (len(card["dependents"]),
                      ", ".join("hyp %s (%s)" % (d["hypothesis_id"], d["subject"])
                                for d in card["dependents"])), 2))


def legend():
    return "  ".join("%s=%s/%s" % (t, v["colour"], v["line"])
                     for t, v in TAG_STYLE.items() if t)


def header(graph):
    c = graph.counts()
    hr("=")
    print("  Nigerian medicinal-plant evidence graph - Relate single-file store")
    print("  store: %s" % graph.path)
    print("  %d nodes (%s), %d relationships"
          % (c["total_nodes"],
             ", ".join("%s %d" % (k, v) for k, v in sorted(c["nodes"].items())),
             c["total_edges"]))
    print("  Link tags: VERIFIED | DISPUTED | INCONCLUSIVE | UNASSESSED | REJECTED "
          "| HYPOTHESIS")
    print("  Path tag = weakest hop. Only an all-VERIFIED path is asserted.")
    hr("=")
