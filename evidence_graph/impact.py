"""Error propagation: what falls over if a verified link turns out to be wrong.

The simulation never touches the committed store. It copies it, marks the anchor's
evidence rows REJECTED in the copy, and re-reads the graph through the same tagging
rules - so the result is what the agent would actually say if the retraction were real,
not a hand-written guess at it.
"""
from __future__ import annotations

import os
import shutil
import tempfile

import relate

from .core import Graph


def simulate_rejection(compound, target, store=None):
    """Reject one verified link on a throwaway copy and report the fallout."""
    src = Graph(store, read_only=True)
    try:
        ckey = src.resolve(compound, "Compound")
        tkey = src.resolve(target, "Target")
        if not ckey or not tkey:
            return {"error": "could not resolve the compound or the target"}
        before = src.hop_compound_target(ckey, tkey)
        names = {"compound": src.label_of(ckey), "target": src.label_of(tkey)}
        dependents = src.dependents(ckey, tkey)
        path = src.path
    finally:
        src.close()

    tmpdir = tempfile.mkdtemp(prefix="evidence-graph-whatif-")
    copy = os.path.join(tmpdir, "throwaway.rl")
    shutil.copy(path, copy)
    try:
        conn = relate.connect(copy)
        try:
            conn.execute("""
                MATCH (c:Compound)-[:HAS_EVIDENCE]->(e:Evidence)
                     -[:EVIDENCE_FOR_TARGET]->(t:Target)
                WHERE c.key = $c AND t.key = $t AND e.assessment = 'VERIFIED'
                SET e.assessment = 'REJECTED',
                    e.signoff_followup = 'SIMULATED RETRACTION - what-if only'
            """, {"c": ckey, "t": tkey})
            conn.commit()
        finally:
            conn.close()

        g = Graph(copy, read_only=True)
        try:
            after = g.hop_compound_target(ckey, tkey)
            fallout = []
            for d in g.dependents(ckey, tkey):
                own = g.hop_compound_target(d["subject_key"], d["target_key"])
                fallout.append({
                    "hypothesis_id": d["hypothesis_id"],
                    "subject": d["subject"], "subject_key": d["subject_key"],
                    "target": d["target"], "target_key": d["target_key"],
                    "confidence": d["confidence"],
                    "status": "UNSUPPORTED",
                    "why": ("its only basis was %s -> %s, which is now %s"
                            % (names["compound"], names["target"], after.tag)),
                    "own_link_tag_before": own.tag,
                })
            paths = [p.as_dict() for p in g.paths_from(ckey)]
        finally:
            g.close()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    return {
        "compound": names["compound"], "target": names["target"],
        "compound_key": ckey, "target_key": tkey,
        "tag_before": before.tag, "tag_after": after.tag,
        "reason_before": before.reason, "reason_after": after.reason,
        "dependent_count": len(dependents),
        "unsupported": fallout,
        "paths_after": paths,
        "headline": ("%d proposed lead(s) depended on this link. Retract it and every "
                     "one of them is UNSUPPORTED." % len(fallout)) if fallout
                    else "Nothing else depends on this link.",
        "store_was_copied": True,
    }
