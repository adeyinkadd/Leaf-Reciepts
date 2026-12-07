#!/usr/bin/env bash
# Build dist/nigerian-evidence-graph.mcpb, a double-click install for Claude Desktop.
# Needs Node (for npx). Python dependencies are resolved by Claude Desktop's uv runtime.
set -euo pipefail
cd "$(dirname "$0")/.."
STAGE=$(mktemp -d)
mkdir -p "$STAGE/data" dist
cp mcpb/manifest.json mcpb/pyproject.toml mcp_server.py LICENSE "$STAGE/"
cp -r evidence_graph "$STAGE/evidence_graph"
find "$STAGE" -name __pycache__ -prune -exec rm -rf {} +
cp data/nigerian_kg.rl "$STAGE/data/"
npx --yes @anthropic-ai/mcpb validate "$STAGE/manifest.json"
npx --yes @anthropic-ai/mcpb pack "$STAGE" dist/nigerian-evidence-graph.mcpb
rm -rf "$STAGE"
