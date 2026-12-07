"""Summarise the mesh rows written by geometry_audit.py."""
import collections
import json
import sys

SRC = sys.argv[1]
with open(SRC, encoding="utf-8") as stream:
    data = json.load(stream)
meshes = [row for row in data["rows"] if row["type"] == "mesh"]
print("MESH count", len(meshes))
print("intermediate", sum(1 for r in meshes if r.get("intermediate")))
print("skinned", sum(1 for r in meshes if r.get("skin")))
print("shaded", sum(1 for r in meshes if r.get("shading")))
print("uv sets", collections.Counter(tuple(r.get("uv_sets") or []) for r in meshes))
print("vertices", collections.Counter(r.get("vertices") for r in meshes).most_common(10))
print("faces", collections.Counter(r.get("faces") for r in meshes).most_common(10))
print("shape names", collections.Counter(r["node"].split("|")[-1] for r in meshes).most_common(12))
print("parent names", collections.Counter(r["parent"].split("|")[-1] for r in meshes).most_common(12))
print("skin clusters", collections.Counter(s for r in meshes for s in (r.get("skin") or [])).most_common(10))
print("shading groups", collections.Counter(s for r in meshes for s in (r.get("shading") or [])).most_common(10))
print("incoming sources", collections.Counter(c.split(".")[0] for r in meshes for c in (r.get("in_connections") or [])).most_common(10))
print("--- mesh rows ---")
for row in meshes:
    print(row["node"].split("|")[-1], "|", row["parent"].split("|")[-1],
          "| v", row.get("vertices"), "f", row.get("faces"),
          "| uv", len(row.get("uv_sets") or []),
          "| skin", ",".join(row.get("skin") or []),
          "| sg", ",".join(row.get("shading") or []),
          "| int", row.get("intermediate"))
