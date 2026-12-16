"""Canada's own games. World Cup qualifiers: scores and game leaders from Wikipedia (CC BY-SA), read on every build.
2024 Olympics: box scores from ESPN, saved once in data/canada_olympics.json (python canada.py olympics).
Nothing here comes from FIBA's site: its terms do not allow copying its statistics."""
import datetime as dt
import json
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).parent
SAVED, OLY = ROOT / "data" / "canada_games.json", ROOT / "data" / "canada_olympics.json"
UA = {"User-Agent": "mens-tracker/0.1"}
PAGE = "2027 FIBA Basketball World Cup qualification (Americas)"
LINK = "https://en.wikipedia.org/wiki/2027_FIBA_Basketball_World_Cup_qualification_(Americas)"
TEAMS = {"BAH": "Bahamas", "PUR": "Puerto Rico", "JAM": "Jamaica", "PAN": "Panama", "ARG": "Argentina", "URU": "Uruguay"}


def plain(s):
    s = re.sub(r"<ref.*?(</ref>|/>)|<[^>]+>", "", s)
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\{\{[^{}|]*\|([^{}|]*)[^{}]*\}\}", r"\1", s)
    return s.replace("'''", "").replace("''", "").replace("&nbsp;", " ").strip()


def qualifiers():
    try:
        r = requests.get("https://en.wikipedia.org/w/index.php", params={"title": PAGE, "action": "raw"}, headers=UA, timeout=40)
        r.raise_for_status()
        out = []
        for b in re.findall(r"\{\{[Bb]asketballbox.*?\n\}\}", r.text, re.S):
            f = lambda k: plain((re.search(rf"\|[ \t]*{k}[ \t]*=[ \t]*(.*)", b) or ["", ""])[1])
            a, h = f("teamA"), f("teamB")
            if "CAN" not in (a, h):
                continue
            us, them = (("A", "1"), ("B", "2")) if a == "CAN" else (("B", "2"), ("A", "1"))
            n = lambda s: int(s) if s.isdigit() else None
            lead = lambda i: [f(f"points{i}"), f(f"rebounds{i}"), f(f"assist{i}")]
            opp = h if a == "CAN" else a
            out.append({"d": dt.datetime.strptime(f("date"), "%d %B %Y").date().isoformat(), "opp": TEAMS.get(opp, opp), "home": a == "CAN", "place": f("place"),
                        "us": n(f("score" + us[0])), "them": n(f("score" + them[0])), "lead": lead(us[1]), "olead": lead(them[1])})
        out.sort(key=lambda g: g["d"])
        assert len(out) >= 10, f"only {len(out)} games"
        SAVED.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    except Exception as e:  # noqa: BLE001 - the last saved list stays in use
        print(f"::warning::Canada games: {type(e).__name__}: {e}")
    return json.loads(SAVED.read_text())


def olympics():
    base, out, who = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-olympics-basketball/", [], {}
    for d in ("20240727", "20240730", "20240802", "20240806"):
        for e in requests.get(base + "scoreboard", params={"dates": d}, headers=UA, timeout=30).json()["events"]:
            c = {x["team"]["abbreviation"]: x for x in e["competitions"][0]["competitors"]}
            if "CAN" not in c:
                continue
            opp = next(v for k, v in c.items() if k != "CAN")
            out.append({"d": f"{d[:4]}-{d[4:6]}-{d[6:]}", "opp": opp["team"]["displayName"], "us": int(c["CAN"]["score"]), "them": int(opp["score"])})
            s = requests.get(base + "summary", params={"event": e["id"]}, headers=UA, timeout=30).json()
            st = next(t for t in s["boxscore"]["players"] if t["team"]["abbreviation"] == "CAN")["statistics"][0]
            for a in st["athletes"]:
                v = dict(zip(st["names"], a["stats"]))
                if not v or not v["MIN"].isdigit() or v["MIN"] == "0":
                    continue
                p = who.setdefault(a["athlete"]["displayName"], dict.fromkeys(("gp", "min", "pts", "reb", "ast", "stl", "blk", "tov", "fgm", "fga", "tpm", "tpa", "ftm", "fta"), 0))
                p["gp"] += 1
                for k, n in (("min", "MIN"), ("pts", "PTS"), ("reb", "REB"), ("ast", "AST"), ("stl", "STL"), ("blk", "BLK"), ("tov", "TO")):
                    p[k] += int(v[n])
                for m, n in (("fg", "FG"), ("tp", "3PT"), ("ft", "FT")):
                    x, y = map(int, v[n].split("-"))
                    p[m + "m"] += x
                    p[m + "a"] += y
                p.setdefault("g", []).append(int(v["PTS"]))
    OLY.write_text(json.dumps({"games": out, "players": [{"name": k, **v} for k, v in sorted(who.items(), key=lambda x: -x[1]["pts"])]}, ensure_ascii=False, indent=1))


def collect():
    return {"link": LINK, "games": qualifiers(), "oly": json.loads(OLY.read_text())}


if __name__ == "__main__":
    olympics() if "olympics" in sys.argv else print(json.dumps(collect()["games"], ensure_ascii=False, indent=1))
