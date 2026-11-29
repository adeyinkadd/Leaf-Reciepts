#!/usr/bin/env python3
"""Add one signed-off evidence row and watch the graph change. One command.

    python add_evidence.py --compound "Luteolin" --target "Monoamine oxidase B" \\
        --pmid 23993547 --finding "Luteolin inhibited human MAO-B ..." \\
        --signed-by "your name"

It prints the tag on that link before and after - the link moves from grey dashed to
green in the graph view - and records the row in data/curator_additions.json.

By default it writes to a THROWAWAY COPY of the store (data/nigerian_kg.demo.rl),
created on first use. The committed store and the source SQLite curation database are
both left alone. Pass --in-place to write to the committed store instead, and
--dry-run to see the effect without writing anything.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import relate                                        # noqa: E402
from evidence_graph import Graph                     # noqa: E402
from evidence_graph import report                    # noqa: E402

ADDITIONS = os.path.join(HERE, "data", "curator_additions.json")
COMMITTED = os.path.join(HERE, "data", "nigerian_kg.rl")
THROWAWAY = os.path.join(HERE, "data", "nigerian_kg.demo.rl")


def throwaway_store():
    """A copy of the committed store, so a demo never edits the real one."""
    import shutil
    if not os.path.exists(THROWAWAY):
        shutil.copy(os.environ.get("RELATE_STORE") or COMMITTED, THROWAWAY)
    return THROWAWAY


def show(g, ckey, tkey, when):
    hop = g.hop_compound_target(ckey, tkey)
    print("  %-7s %-26s %s" % (when, report.tag_phrase(hop.tag), hop.reason))
    for c in hop.citations:
        print(report.wrap("citation: PMID %s - %s" % (c.get("pmid"), c.get("citation")), 10))
    return hop.tag


def main(argv=None):
    report.enable_utf8()
    ap = argparse.ArgumentParser(description="Add a signed-off evidence row.")
    ap.add_argument("--compound", required=True, help="name or node key")
    ap.add_argument("--target", required=True, help="name or node key")
    ap.add_argument("--pmid", required=True)
    ap.add_argument("--finding", required=True, help="what the paper actually showed")
    ap.add_argument("--signed-by", required=True,
                    help="the human taking responsibility for this row")
    ap.add_argument("--citation", default="", help="full citation text")
    ap.add_argument("--study-type", default="in_vitro")
    ap.add_argument("--direction", default="confirms",
                    choices=["confirms", "refutes", "no_effect", "inconclusive"])
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--in-place", action="store_true",
                    help="write to the committed store instead of a throwaway copy")
    a = ap.parse_args(argv)

    target_store = (os.environ.get("RELATE_STORE") or COMMITTED) if a.in_place \
        else throwaway_store()

    with Graph(target_store, read_only=True) as g:
        ckey = g.resolve(a.compound, "Compound")
        tkey = g.resolve(a.target, "Target")
        if not ckey or not tkey:
            print("could not find %s in the graph"
                  % ("compound %r" % a.compound if not ckey else "target %r" % a.target))
            return 2
        cname, tname = g.label_of(ckey), g.label_of(tkey)
        store = g.path
        print("  store: %s%s" % (os.path.relpath(store, HERE),
                                 "" if a.in_place else "  (throwaway copy)"))
        print("%s  ->  %s" % (cname, tname))
        before = show(g, ckey, tkey, "before")
        next_id = g.q("MATCH (e:Evidence) RETURN max(e.evidence_id) AS m")[0]["m"] + 1

    row = {"evidence_id": int(next_id), "key": "evidence:%d" % next_id,
           "compound_key": ckey, "target_key": tkey,
           "assessment": "VERIFIED", "assessment_own": "VERIFIED",
           "direction": a.direction, "study_type": a.study_type,
           "pmid": str(a.pmid), "citation_full": a.citation or ("PMID:%s" % a.pmid),
           "key_finding": a.finding, "human_verified": True,
           "verified_by": a.signed_by, "verification_date": a.date,
           "added_by_curator_tool": True}

    if a.dry_run:
        print("\n  dry run - nothing written. The row that would be added:")
        print(report.wrap(json.dumps(row, indent=1), 4))
        return 0

    conn = relate.connect(store)
    try:
        props = {k: v for k, v in row.items() if k not in ("compound_key", "target_key")}
        assign = ", ".join("%s: $%s" % (k, k) for k in props)
        conn.execute("CREATE (:Evidence {%s})" % assign, props)
        conn.execute("MATCH (c {key:$c}), (e {key:$e}) "
                     "CREATE (c)-[:HAS_EVIDENCE {assessment:'VERIFIED'}]->(e)",
                     {"c": ckey, "e": row["key"]})
        conn.execute("MATCH (e {key:$e}), (t {key:$t}) CREATE (e)-[:EVIDENCE_FOR_TARGET "
                     "{direction:$d, assessment:'VERIFIED'}]->(t)",
                     {"e": row["key"], "t": tkey, "d": a.direction})
        conn.commit()
    finally:
        conn.close()

    adds = []
    if os.path.exists(ADDITIONS):
        adds = json.load(open(ADDITIONS))
    adds.append(row)
    with open(ADDITIONS, "w") as f:
        json.dump(adds, f, indent=1)

    with Graph(target_store, read_only=True) as g:
        after = show(g, ckey, tkey, "after")
        dep = g.dependents(ckey, tkey)
    print("\n  wrote ev%d to %s and recorded it in %s"
          % (next_id, os.path.basename(store), os.path.relpath(ADDITIONS, HERE)))
    if before != after:
        print("  the link moved from %s to %s."
              % (report.tag_phrase(before), report.tag_phrase(after)))
    else:
        print("  the link stayed %s." % report.tag_phrase(after))
    if dep:
        print("  %d proposed lead(s) hang off this link." % len(dep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
