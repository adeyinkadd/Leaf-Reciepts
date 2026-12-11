#!/usr/bin/env python3
"""Sign off one target -> disease link against a primary paper. One command.

    python sign_disease_link.py --target "NF-kB" --disease "chronic myelogenous leukemia" \\
        --pmid 9531535 --finding "what the paper showed" --signed-by "your name"

It prints the weakest-hop tag of every plant-to-disease path through that link before
and after. By default it writes to a THROWAWAY COPY of the store
(data/nigerian_kg.demo.rl). Pass --in-place to record the sign-off in
data/disease_signoffs.csv and write it to the committed store, and --dry-run to see
the effect without writing anything.
"""
from __future__ import annotations

import argparse
import datetime
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import relate                                                     # noqa: E402
from evidence_graph import Graph, report                          # noqa: E402
from evidence_graph.cypher_paths import weakest_hop_paths         # noqa: E402
from evidence_graph.disease_signoffs import SET_SIGNOFF, append   # noqa: E402

COMMITTED = os.path.join(HERE, "data", "nigerian_kg.rl")
THROWAWAY = os.path.join(HERE, "data", "nigerian_kg.demo.rl")


def paths_through(store, tkey, dkey):
    with Graph(store, read_only=True) as g:
        return [r for r in weakest_hop_paths(g)
                if r["target_key"] == tkey and r["disease_key"] == dkey]


def show(rows, when):
    for r in rows:
        print("  %-7s %-11s %s -> %s -> %s -> %s   (hops: %s, %s, %s)"
              % (when, r["path_tag"], r["plant"], r["compound"], r["target"],
                 r["disease"], r["plant_hop"], r["target_hop"], r["disease_hop"]))


def main(argv=None):
    report.enable_utf8()
    ap = argparse.ArgumentParser(description="Sign off a target -> disease link.")
    ap.add_argument("--target", required=True, help="name or node key")
    ap.add_argument("--disease", required=True, help="name or node key")
    ap.add_argument("--pmid", required=True)
    ap.add_argument("--finding", required=True, help="what the paper actually showed")
    ap.add_argument("--signed-by", required=True,
                    help="the human who read the paper and takes responsibility")
    ap.add_argument("--citation", default="", help="full citation text")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--in-place", action="store_true",
                    help="record the sign-off and write it to the committed store")
    a = ap.parse_args(argv)

    committed = os.environ.get("RELATE_STORE") or COMMITTED
    if a.in_place:
        store = committed
    else:
        if not os.path.exists(THROWAWAY):
            shutil.copy(committed, THROWAWAY)
        store = THROWAWAY

    with Graph(store, read_only=True) as g:
        tkey = g.resolve(a.target, "Target")
        dkey = g.resolve(a.disease, "Disease")
        if not tkey or not dkey:
            print("could not find %s in the graph"
                  % ("target %r" % a.target if not tkey else "disease %r" % a.disease))
            return 2
        if not g.q("MATCH (t:Target {key:$t})-[:RELEVANT_TO_DISEASE]->(d:Disease {key:$d}) "
                   "RETURN count(*) AS n", {"t": tkey, "d": dkey})[0]["n"]:
            print("there is no %s -> %s link to sign off"
                  % (g.label_of(tkey), g.label_of(dkey)))
            return 2
        print("  store: %s%s" % (os.path.relpath(store, HERE),
                                 "" if a.in_place else "  (throwaway copy)"))
        print("  %s -> %s\n" % (g.label_of(tkey), g.label_of(dkey)))

    show(paths_through(store, tkey, dkey), "before")
    row = {"target_key": tkey, "disease_key": dkey, "pmid": str(a.pmid),
           "citation": a.citation or "PMID:%s" % a.pmid, "finding": a.finding,
           "signed_by": a.signed_by, "signed_date": a.date}
    if a.dry_run:
        print("\n  dry run - nothing written.")
        return 0

    conn = relate.connect(store)
    try:
        conn.execute(SET_SIGNOFF, row)
        conn.commit()
    finally:
        conn.close()
    if a.in_place:
        append(row)
    print()
    show(paths_through(store, tkey, dkey), "after")
    print("\n  signed off PMID %s by %s on %s%s"
          % (a.pmid, a.signed_by, a.date,
             ", recorded in data/disease_signoffs.csv" if a.in_place else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
