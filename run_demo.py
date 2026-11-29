#!/usr/bin/env python3
"""Run the prepared demo questions against the committed Relate store.

    python run_demo.py            # the seven demo questions
    python run_demo.py --json     # machine-readable answers, for tests
    python run_demo.py "free text question"   # experimental, needs RELATE_AGENT_LLM=1

No API key, no network, no database server.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from evidence_graph import Graph                      # noqa: E402
from evidence_graph import llm, questions, report     # noqa: E402


def main(argv):
    report.enable_utf8()
    as_json = "--json" in argv
    free_text = [a for a in argv[1:] if not a.startswith("--")]
    try:
        g = Graph()
    except FileNotFoundError as exc:
        print(exc)
        return 2
    try:
        if free_text:
            if not llm.enabled():
                print("Free-text mode is off. It is experimental: set "
                      "RELATE_AGENT_LLM=1 and ANTHROPIC_API_KEY to enable it.\n"
                      "The prepared questions run with no key:  python run_demo.py")
                return 1
            res = llm.ask(g, " ".join(free_text))
            return 0 if not res.get("error") else 1
        if as_json:
            print(json.dumps(questions.run_all(g, quiet=True), indent=1, default=str))
            return 0
        report.header(g)
        questions.run_all(g)
        print()
        print("  Every link above carries a tag. Only VERIFIED means a human signed "
              "off a primary source.")
        return 0
    finally:
        g.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
