"""Names people actually type must reach the right node, and never a neighbouring protein."""
from __future__ import annotations

import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from evidence_graph import Graph  # noqa: E402


@pytest.fixture(scope="module")
def g():
    return Graph()


@pytest.mark.parametrize("compound,target,tag,target_name", [
    ("Biochanin A", "MAO-B", "VERIFIED", "Monoamine oxidase B"),
    ("Biochanin", "MAOB", "VERIFIED", "Monoamine oxidase B"),
    ("Genistein", "MAO-B", "HYPOTHESIS", "Monoamine oxidase B"),
    ("Biochanin", "MAO-A", "HYPOTHESIS", "Monoamine oxidase"),
    ("Biochanin", "Monoamine oxidase", "HYPOTHESIS", "Monoamine oxidase"),
    ("Biochanin A", "CB1", None, "CB1"),
])
def test_names_resolve_to_the_right_protein(g, compound, target, tag, target_name):
    card = g.check_link(compound, target)
    assert card.get("error") is None
    assert card["tag"] == tag
    assert card["target"]["name"] == target_name
