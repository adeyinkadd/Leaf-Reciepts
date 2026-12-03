#!/usr/bin/env python3
"""Local web interface for the evidence graph.

    python serve.py              # http://127.0.0.1:8000
    python serve.py --port 8080

Guided mode is the default and needs no API key and no network. Free-text mode
appears only when RELATE_AGENT_LLM=1, is labelled experimental, and is force-disabled
when RELATE_PUBLIC=1.

Standard library only: http.server plus the evidence_graph package.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import traceback
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from evidence_graph import Graph, TAG_STYLE          # noqa: E402
from evidence_graph import llm, report               # noqa: E402
from evidence_graph.impact import simulate_rejection  # noqa: E402

WEB = HERE / "web"

# A Relate connection is thread-affine (DB-API threadsafety = 1): it may only be used
# by the thread that opened it. http.server dispatches on whichever thread is serving,
# so each thread gets its own read-only handle.
_LOCAL = threading.local()
_STORE = None


def graph():
    g = getattr(_LOCAL, "graph", None)
    if g is None:
        g = Graph(_STORE)
        _LOCAL.graph = g
    return g


def payload(handler, obj, status=200):
    body = json.dumps(obj, default=str).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def log_message(self, fmt, *args):   # quieter console
        if os.environ.get("RELATE_VERBOSE") == "1":
            super().log_message(fmt, *args)

    # -- API ---------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return super().do_GET()
        qs = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            payload(self, self.api(u.path, qs))
        except Exception as exc:                       # never show a raw traceback
            if os.environ.get("RELATE_VERBOSE") == "1":
                traceback.print_exc()
            payload(self, {"error": "%s: %s" % (type(exc).__name__, exc)}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        if u.path != "/api/ask":
            return payload(self, {"error": "not found"}, 404)
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
            if not llm.enabled():
                return payload(self, {"error": "free-text mode is disabled"}, 403)
            res = llm.ask(graph(), body.get("question", ""), echo=False)
            payload(self, res)
        except Exception as exc:
            if os.environ.get("RELATE_VERBOSE") == "1":
                traceback.print_exc()
            payload(self, {"error": "%s: %s" % (type(exc).__name__, exc)}, 500)

    def api(self, path, qs):
        g = graph()
        if path == "/api/meta":
            c = g.counts()
            return {"counts": c, "legend": TAG_STYLE, "store": os.path.basename(g.path),
                    "store_bytes": os.path.getsize(g.path),
                    "llm_enabled": llm.enabled(),
                    "public": os.environ.get("RELATE_PUBLIC") == "1",
                    "picks": {
                        "Species": g.list_nodes("Species")[:200],
                        "Compound": [n for n in g.list_nodes("Compound")
                                     if n.get("role") == "anchor"],
                        "Target": g.list_nodes("Target")[:400]}}
        if path == "/api/search":
            return {"results": g.search(qs.get("q", ""))}
        if path == "/api/check":
            return g.check_link(qs.get("compound", ""), qs.get("target", ""))
        if path == "/api/paths":
            key = g.resolve(qs.get("key", ""))
            return {"key": key,
                    "paths": [p.as_dict() for p in g.paths_from(key)] if key else []}
        if path == "/api/graph":
            key = g.resolve(qs.get("key", ""))
            return g.neighbourhood(key) if key else {"nodes": [], "edges": []}
        if path == "/api/hypothesis":
            return g.explain_hypothesis(qs.get("id", "0"))
        if path == "/api/depends":
            ck = g.resolve(qs.get("compound", ""), "Compound")
            tk = g.resolve(qs.get("target", ""), "Target")
            if not ck or not tk:
                return {"error": "could not resolve compound or target"}
            return {"compound": g.label_of(ck), "target": g.label_of(tk),
                    "dependents": g.dependents(ck, tk)}
        if path == "/api/whatif":
            return simulate_rejection(qs.get("compound", ""), qs.get("target", ""),
                                      store=g.path)
        if path == "/api/loadbearing":
            return {"links": g.load_bearing_links(int(qs.get("min", "2")))}
        return {"error": "no such endpoint"}


def main():
    global _STORE
    report.enable_utf8()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    try:
        g = graph()
    except FileNotFoundError as exc:
        print(exc)
        return 2
    _STORE = g.path
    c = g.counts()
    print("Nigerian medicinal-plant evidence graph")
    print("  store      %s (%.0f KB)" % (os.path.basename(g.path),
                                         os.path.getsize(g.path) / 1024))
    print("  graph      %d nodes, %d relationships"
          % (c["total_nodes"], c["total_edges"]))
    print("  free text  %s" % ("ON (experimental)" if llm.enabled()
                               else "off - guided mode only"))
    print("  open       http://%s:%d" % (args.host, args.port))
    print("  browser    http://%s:%d/wasm/  (same graph, in WebAssembly)"
          % (args.host, args.port))
    print("  stop       Ctrl-C")
    srv = HTTPServer((args.host, args.port), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        srv.server_close()
        g.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
