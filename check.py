"""Run before publishing: stops a broken build from replacing a good site.  python check.py [previous player count]"""
import json
import sys
from pathlib import Path

t = (Path(__file__).parent / "docs" / "index.html").read_text()
d = json.JSONDecoder().raw_decode(t, t.index("const DATA = ") + 13)[0]
n = sum(p["covered"] for p in d["players"])
lv = {}
for p in d["players"]:
    if p["covered"]:
        lv[p.get("level", "?")] = lv.get(p.get("level", "?"), 0) + 1
print(f"{n} players with games", lv, "| stale leagues:", d["stale"] or "none", "| next games:", sum(bool(p.get("next")) for p in d["players"]))
assert n > 600, "too few players with games"
assert lv.get("NBA", 0) >= 10 and lv.get("NCAA", 0) >= 100 and lv.get("U SPORTS", 0) >= 350 and lv.get("Overseas", 0) >= 35, "a level is missing"
assert sum("adj" in p for p in d["players"]) >= 400, "league-adjusted ratings are missing"
assert len(d["canada"]["games"]) >= 10, "Canada games are missing"
assert len(d["stale"]) <= 8, "most leagues failed today"
