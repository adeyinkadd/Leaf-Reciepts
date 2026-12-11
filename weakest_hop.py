#!/usr/bin/env python3
"""Run the weakest-hop rule as one Cypher query against the committed Relate store.

    python weakest_hop.py            # every plant -> compound -> target -> disease path
    python weakest_hop.py Olax       # only paths whose plant, compound, target or
                                     # disease name contains "Olax"

The query is cypher/weakest_hop.cypher. Each hop is tagged from its evidence rows
inside the query, and the path takes the tag of its weakest hop.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from evidence_graph import Graph, report                     # noqa: E402
from evidence_graph.cypher_paths import weakest_hop_paths    # noqa: E402

ORDER = ("VERIFIED", "DISPUTED", "INCONCLUSIVE", "UNASSESSED", "HYPOTHESIS", "REJECTED")


def main(argv):
    report.enable_utf8()
    match = " ".join(a for a in argv[1:] if not a.startswith("--")) or None
    try:
        g = Graph()
    except FileNotFoundError as exc:
        print(exc)
        return 2
    try:
        rows = weakest_hop_paths(g, match)
    finally:
        g.close()
    if not rows:
        print("No paths match %r." % match)
        return 1
    print("cypher/weakest_hop.cypher, run by Relate: %d path(s)%s\n"
          % (len(rows), " matching %r" % match if match else ""))
    shown = rows if match else rows[:12]
    for r in shown:
        names = [r["plant"], r["compound"], r["target"]] + (
            [r["disease"]] if r["disease"] else [])
        hops = [r["plant_hop"], r["target_hop"]] + (
            [r["disease_hop"]] if r["disease_hop"] else [])
        print("  %-12s %s" % (r["path_tag"], " -> ".join(names)))
        print("  %-12s hops: %s" % ("", ", ".join(hops)))
    if len(shown) < len(rows):
        print("  ... and %d more (pass a name to filter)" % (len(rows) - len(shown)))
    tally = Counter(r["path_tag"] for r in rows)
    print("\n  " + ", ".join("%s %d" % (t, tally[t]) for t in ORDER if tally[t]))
    print("  A path is asserted only when every hop is VERIFIED. %d of %d are."
          % (sum(r["asserted"] for r in rows), len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
