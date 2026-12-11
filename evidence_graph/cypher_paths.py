"""The weakest-hop rule as one Cypher query, run by Relate.

core.py tags links and paths in Python. cypher/weakest_hop.cypher states the same
rules in Cypher, so the whole plant -> compound -> target -> disease traversal and its
tagging run inside the engine. verify.py holds the two to the same answer on every path.
"""
from __future__ import annotations

from pathlib import Path as _FsPath

from .core import Path

QUERY_FILE = _FsPath(__file__).resolve().parent.parent / "cypher" / "weakest_hop.cypher"


def weakest_hop_query():
    return QUERY_FILE.read_text(encoding="utf-8")


def weakest_hop_paths(g, match=None):
    """Every tagged path, strongest first. `match` keeps paths whose plant, compound,
    target or disease name contains it (case-insensitive)."""
    rows = g.q(weakest_hop_query())
    if match:
        m = match.lower()
        rows = [r for r in rows
                if any(m in (r[k] or "").lower()
                       for k in ("plant", "compound", "target", "disease"))]
    return rows


def disagreements(g, rows):
    """Paths where the Cypher tags differ from the Python rules in core.py."""
    bad = []
    for r in rows:
        hops = [g.hop_compound_species(r["compound_key"], r["species_key"]),
                g.hop_compound_target(r["compound_key"], r["target_key"])]
        if r["disease_key"]:
            hops.append(g.hop_target_disease(r["target_key"], r["disease_key"]))
        expect = (hops[0].tag, hops[1].tag,
                  hops[2].tag if len(hops) > 2 else None, Path(hops).tag)
        got = (r["plant_hop"], r["target_hop"], r["disease_hop"], r["path_tag"])
        if expect != got:
            bad.append((r["plant"], r["compound"], r["target"], r["disease"],
                        expect, got))
    return bad
