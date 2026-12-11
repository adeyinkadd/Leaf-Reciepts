"""Human sign-offs on target -> disease links.

The exported slice carries three target-to-disease edges with no evidence behind them,
so every plant-to-disease path stops at UNASSESSED. A curator who has read a primary
paper for one of those edges records it in data/disease_signoffs.csv. The loader, the
browser bundle and sign_disease_link.py all apply that file the same way: the paper and
the signer are written onto the edge itself, and only an edge carrying both reads
VERIFIED.
"""
from __future__ import annotations

import csv
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIGNOFFS = os.path.join(HERE, "data", "disease_signoffs.csv")
FIELDS = ["target_key", "disease_key", "pmid", "citation", "finding",
          "signed_by", "signed_date"]

SET_SIGNOFF = (
    "MATCH (t:Target {key: $target_key})-[r:RELEVANT_TO_DISEASE]->"
    "(d:Disease {key: $disease_key}) "
    "SET r.signed_pmid = $pmid, r.signed_citation = $citation, "
    "r.signed_finding = $finding, r.signed_by = $signed_by, "
    "r.signed_date = $signed_date")


def load(path=SIGNOFFS):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return [row for row in csv.DictReader(fh)
                if row.get("pmid") and row.get("signed_by")]


def append(row, path=SIGNOFFS):
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in FIELDS})


def statements(path=SIGNOFFS):
    """[cypher, params] pairs that write every recorded sign-off onto its edge."""
    return [[SET_SIGNOFF, {k: row.get(k, "") for k in FIELDS}] for row in load(path)]
