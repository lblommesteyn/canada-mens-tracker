"""Slow-changing facts, refreshed now and then rather than daily (python history.py), saved in data/:
  careers_usports.json  every U SPORTS player's regular-season line for each earlier season, position, height, eligibility (usportshoops.ca)
  careers_cebl.json     CEBL seasons 2019-2025 (Genius LiveStats)
  careers_europe.json   EuroLeague and EuroCup per-game averages, 2015-16 on (EuroLeague API)
  combine.json          NBA Draft Combine measurements since 2000 (NBA stats)
  bio.json              birth date, height, weight, position (EuroLeague, G League, Wikidata)
"""
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import requests

import feeds
import rosters as schools
from players import key

DATA = Path(__file__).parent / "data"
UA = {"User-Agent": "mens-tracker/0.1"}
HOOPS = "https://usportshoops.ca/history"
TEAMS = {"StFX": "StFX", "TMU": "TMUnow", "Laurier": "WLUteam", "UBCO": "UBCOKN", "UFV": "UFV", "Saint Mary's": "Saint+Marys", "Queen's": "Queens", "Bishop's": "Bishops",
         "Cape Breton": "Cape+Breton", "Ontario Tech": "Ontario+Tech", "Thompson Rivers": "Thompson+Rivers", "Trinity Western": "Trinity+Western", "Mount Royal": "Mount+Royal"}


def save(name, obj):
    (DATA / name).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    print(f"{name}: {len(obj)}")


def page(url):
    for i in range(4):  # a small volunteer-run archive: go slowly, and wait longer if it drops us
        time.sleep(3)
        try:
            r = requests.get(url, headers=UA, timeout=60)
            break
        except requests.RequestException:
            if i == 3:
                raise
            time.sleep(60 * (i + 1))
    r.encoding = "utf-8"
    return r.text


def cells(row):
    return [schools.clean(x) for x in re.split(r"<t[dh][^>]*>", row, flags=re.I)[1:]]


def usports():
    out = json.loads((DATA / "careers_usports.json").read_text()) if (DATA / "careers_usports.json").exists() else {}
    for school in schools.SITES:
        q = TEAMS.get(school, school)
        t = page(f"{HOOPS}/teamseason.php?Season=2026-27&Gender=MBB&Team={q}")
        t = t[t.find("Hometown"):]
        found = 0
        for row in re.split(r"<tr", t, flags=re.I):
            m = re.search(r"person\.php\?(?:Gender=MBB&)?Person=([a-z0-9-]+)[^>]*>(.*?)</a>", row, re.I | re.S)
            c = cells(row)
            i = next((i for i, x in enumerate(c) if re.fullmatch(r"Guard|Forward|Wing|Post|Garde|Aili?[eè]re?|Ailier|Pivot|Cent(?:er|re)|[GFC](?:/[GFC])?", x)), None)
            if not m or i is None or len(c) < i + 4:
                continue
            found += 1
            k = f"{school}|{key(schools.clean(m[2]))}"
            if k in out:
                continue
            pos = {"garde": "G", "guard": "G", "wing": "F", "forward": "F", "post": "C", "pivot": "C", "centre": "C", "center": "C"}.get(c[i].lower(), "F" if c[i].lower().startswith("ail") else c[i][:1])
            rec = {"pos": pos, "ht": c[i + 1], "elig": c[i + 2], "home": c[i + 3], "seasons": []}
            p = page(f"{HOOPS}/person.php?Person={m[1]}")
            teams = {}
            play = p[p.find("Playing career"):p.find("Career regular")]
            for r in re.split(r"<tr", play, flags=re.I):
                x = cells(r)
                if len(x) > 1 and re.fullmatch(r"\d{4}-\d\d", x[0]):
                    teams[x[0]] = re.sub(r"^MBB-", "", x[1])
            a = p.find("Career regular")
            b = min([x for x in (p.find("Career playoff", a), p.find("Career national", a), p.find("Overall career", a), len(p)) if x > 0])
            for r in re.split(r"<tr", p[a:b] if a > 0 else "", flags=re.I):
                x = cells(r)  # Season GP-GS Mins MPG 3Pt % FG % FT % Reb RPG PF AS TO BL ST Pts PPG
                if len(x) < 19 or not re.fullmatch(r"\d{4}-\d\d", x[0]) or x[0] == "2026-27":
                    continue
                gp = feeds.n(x[1].split("-")[0])
                if not gp:
                    continue
                per = lambda v: round(feeds.n(v) / gp, 1)
                fl = lambda v: float(v) if re.fullmatch(r"[\d.]+", v) else None
                (fga, fta) = (feeds.n(x[6].split("-")[-1]), feeds.n(x[8].split("-")[-1]))
                pts = feeds.n(x[17])
                tsa = fga + 0.44 * fta
                rec["seasons"].append({"y": x[0], "lg": "U SPORTS", "team": teams.get(x[0], ""), "gp": gp, "mpg": fl(x[3]), "ppg": round(pts / gp, 1), "rpg": fl(x[11]),
                                       "apg": per(x[13]), "fg": fl(x[7]), "tp": fl(x[5]), "ft": fl(x[9]), "ts": round(50 * pts / tsa, 1) if tsa else None})
            out[k] = rec
        print(f"  {school}: {found}")
        save("careers_usports.json", out)


def season_lines(games, year, lg):
    agg = defaultdict(list)
    for g in games:
        for t in g["teams"]:
            for p in t["players"]:
                if p["min"] > 0:
                    agg[key(p["name"])].append((g["d"], t["name"], p))
    out = {}
    for k, xs in agg.items():
        xs.sort(key=lambda x: x[0])
        n, s = len(xs), lambda f: sum(x[2][f] for x in xs)
        pct = lambda a, b: round(100 * s(a) / s(b), 1) if s(b) else None
        tsa = s("fga") + 0.44 * s("fta")
        out[k] = {"y": year, "lg": lg, "team": xs[-1][1], "gp": n, "mpg": round(s("min") / n, 1), "ppg": round(s("pts") / n, 1), "rpg": round(s("reb") / n, 1),
                  "apg": round(s("ast") / n, 1), "fg": pct("fgm", "fga"), "tp": pct("tpm", "tpa"), "ft": pct("ftm", "fta"), "ts": round(50 * s("pts") / tsa, 1) if tsa else None}
    return out


def cebl():
    out = defaultdict(list)
    for cid, y in (("23173", 2019), ("26768", 2020), ("29423", 2021), ("33076", 2022), ("35363", 2023), ("37308", 2024), ("40250", 2025)):
        games = feeds.hosted("CEBL", {cid: f"CEBL {y}"}, f"{y}-01-01")
        print(f"  CEBL {y}: {len(games)} games")
        for k, line in season_lines(games, str(y), "CEBL").items():
            out[k].append(line)
    save("careers_cebl.json", out)


def europe():
    out = defaultdict(list)
    pct = lambda v: float(v.strip("%")) if v and v.strip("%") else None
    for code, lg in (("E", "EuroLeague"), ("U", "EuroCup")):
        for y in range(2015, 2026):
            time.sleep(4)
            r = feeds.get(f"{feeds.EL.replace('/v2/', '/v3/')}/{code}/statistics/players/traditional",
                          params={"seasonMode": "Single", "seasonCode": f"{code}{y}", "limit": 1000, "statisticMode": "PerGame"}).json()
            for p in r["players"]:
                last, _, first = p["player"]["name"].partition(",")
                fga, fgm = p["twoPointersAttempted"] + p["threePointersAttempted"], p["twoPointersMade"] + p["threePointersMade"]
                tsa = fga + 0.44 * p["freeThrowsAttempted"]
                out[key(f"{first} {last}")].append({"y": f"{y}-{str(y + 1)[2:]}", "lg": lg, "team": p["player"]["team"]["name"], "gp": int(p["gamesPlayed"]),
                    "mpg": round(p["minutesPlayed"], 1), "ppg": p["pointsScored"], "rpg": p["totalRebounds"], "apg": p["assists"], "fg": round(100 * fgm / fga, 1) if fga else None,
                    "tp": pct(p["threePointersPercentage"]), "ft": pct(p["freeThrowsPercentage"]), "ts": round(50 * p["pointsScored"] / tsa, 1) if tsa else None})
            print(f"  {lg} {y}: {len(r['players'])}")
    save("careers_europe.json", out)


def combine():
    out = {}
    for y in range(2000, 2027):
        time.sleep(1)
        r = requests.get("https://stats.gleague.nba.com/stats/draftcombinestats", params={"LeagueID": "00", "SeasonYear": f"{y}-{str(y + 1)[2:]}"}, headers=UA, timeout=60)
        rs = r.json()["resultSets"][0] if r.ok else {"rowSet": [], "headers": []}
        for x in (dict(zip(rs["headers"], v)) for v in rs["rowSet"]):
            f = lambda k: x.get(k) if x.get(k) not in (None, "", 0) else None
            rec = {"year": y, "ht": f("HEIGHT_WO_SHOES"), "wt": f("WEIGHT"), "ws": f("WINGSPAN"), "reach": f("STANDING_REACH"), "hl": f("HAND_LENGTH"), "hw": f("HAND_WIDTH"),
                   "sv": f("STANDING_VERTICAL_LEAP"), "mv": f("MAX_VERTICAL_LEAP"), "agility": f("LANE_AGILITY_TIME"), "sprint": f("THREE_QUARTER_SPRINT")}
            if any(rec[k] for k in ("ht", "ws", "reach", "mv")):
                out[key(x["PLAYER_NAME"])] = {k: v for k, v in rec.items() if v}
    save("combine.json", out)


def bio():
    out = defaultdict(dict)

    def put(name, src, **kw):
        for k, v in kw.items():
            if v not in (None, "", 0):
                out[key(name)].setdefault(k, v)
    inches = lambda cm: cm / 2.54
    for code in "EU":
        for x in feeds.get(f"{feeds.EL}/{code}/seasons/{code}2026/people?personType=J&limit=2000").json()["data"]:
            p = x["person"]
            last, _, first = p["name"].partition(",")
            put(f"{first} {last}", "EuroLeague", dob=(p.get("birthDate") or "")[:10], ht=round(inches(p["height"]), 1) if p.get("height") else None,
                wt=round(p["weight"] * 2.2046) if p.get("weight") else None, pos=(x.get("positionName") or "")[:1])
        time.sleep(5)
    r = requests.get("https://stats.gleague.nba.com/stats/playerindex", params={"LeagueID": "20", "Season": "2026-27", "Historical": 0}, headers=UA, timeout=60).json()["resultSets"][0]
    for x in (dict(zip(r["headers"], v)) for v in r["rowSet"]):
        h = re.match(r"(\d+)-(\d+)", x["HEIGHT"] or "")
        put(f"{x['PLAYER_FIRST_NAME']} {x['PLAYER_LAST_NAME']}", "G League", ht=int(h[1]) * 12 + int(h[2]) if h else None, wt=feeds.n(x["WEIGHT"]), pos=(x["POSITION"] or "")[:1])
    for f in (feeds.CACHE / "bbl").glob("*.json"):  # Germany: Canadians' profile pages
        for t in json.loads(f.read_text())["teams"]:
            for p in t["players"]:
                n = feeds.CACHE / "bbl_players" / f"{p['ref']}.json"
                if n.exists() and '"CA"' in n.read_text() and "bbl" not in out[key(p["name"])]:
                    out[key(p["name"])]["bbl"] = 1
                    x = feeds.get(f"https://www.easycredit-bbl.de/spieler/{p['ref']}").text
                    g = lambda pat: (re.search(pat, x) or [None, None])[1]
                    put(p["name"], "BBL", dob=g(r'"birthDate":"(\d{4}-\d\d-\d\d)'), ht=round(float(g(r'"height":([\d.]+)') or 0) / 0.0254, 1), wt=round(float(g(r'"weight":([\d.]+)') or 0) * 2.2046),
                        pos=(g(r'"position":"[A-Z_]*?(GUARD|FORWARD|CENTER)"') or "")[:1])
    q = """SELECT ?pLabel ?dob ?posLabel ?h ?w WHERE { ?p wdt:P106 wd:Q3665646; wdt:P27 wd:Q16; wdt:P21 wd:Q6581097; wdt:P569 ?dob. FILTER(YEAR(?dob)>=1986)
      OPTIONAL{?p wdt:P413 ?pos} OPTIONAL{?p p:P2048/psn:P2048/wikibase:quantityAmount ?h} OPTIONAL{?p p:P2067/psn:P2067/wikibase:quantityAmount ?w}
      SERVICE wikibase:label { bd:serviceParam wikibase:language "en,mul,fr". } }"""
    for x in requests.get("https://query.wikidata.org/sparql", params={"query": q, "format": "json"}, headers=UA, timeout=90).json()["results"]["bindings"]:
        v = lambda k: x.get(k, {}).get("value")
        pos = (v("posLabel") or "").lower()
        put(v("pLabel"), "Wikidata", dob=v("dob")[:10] if not v("dob").endswith("01-01T00:00:00Z") else None, ht=round(float(v("h")) / 0.0254, 1) if v("h") else None,
            wt=round(float(v("w")) * 2.2046) if v("w") else None, pos="G" if "guard" in pos else "F" if "forward" in pos or "swing" in pos else "C" if "cent" in pos else None)
    save("bio.json", out)


def espn():
    """NCAA and NBA season lines, 2018-19 to 2024-25, for players ESPN lists as born in Canada and for Canadians in the NBA's own records."""
    import io
    import pandas as pd
    import enrich
    import players as P
    ids = {int(float(r.athlete_id)) for lg in P.TAGS for y in (2025, 2026, 2027) for r in P.canadian(P.rosters(lg, y)).itertuples()}
    ids |= {i for i in P.load_json("espn_found.json", {}).values() if i}
    nba = set(enrich.cached_json("nba_history.json", enrich.nba_history))
    out = defaultdict(list)
    for lg, tag in P.TAGS.items():
        for y in range(2019, 2026):
            r = requests.get(f"{P.REL}/{tag}_player_boxscores/player_box_{y}.parquet", timeout=180)
            b = pd.read_parquet(io.BytesIO(r.content))
            b = b[b.minutes.fillna(0).gt(0) & ~((lg == "NBA") & b.season_type.eq(1))].copy()
            b["k"] = b.athlete_display_name.fillna("").map(key) if lg == "NBA" else ""
            b = b[b.athlete_id.isin(ids) | b.k.isin(nba - {""})]
            for aid, g in b.groupby("athlete_id"):
                n, s = len(g), lambda c: float(g[c].fillna(0).sum())
                pct = lambda m, a: round(100 * s(m) / s(a), 1) if s(a) else None
                tsa = s("field_goals_attempted") + 0.44 * s("free_throws_attempted")
                line = {"y": f"{y - 1}-{str(y)[2:]}", "lg": lg, "team": g.sort_values("game_date").iloc[-1].team_location, "gp": n, "mpg": round(s("minutes") / n, 1), "ppg": round(s("points") / n, 1),
                        "rpg": round(s("rebounds") / n, 1), "apg": round(s("assists") / n, 1), "fg": pct("field_goals_made", "field_goals_attempted"),
                        "tp": pct("three_point_field_goals_made", "three_point_field_goals_attempted"), "ft": pct("free_throws_made", "free_throws_attempted"), "ts": round(50 * s("points") / tsa, 1) if tsa else None}
                out[str(int(aid))].append(line)
                if g.k.iloc[0] in nba:
                    out["nba:" + g.k.iloc[0]].append(line)
            print(f"  {lg} {y}: {b.athlete_id.nunique()}")
    save("careers_espn.json", out)


def usports_all(seasons=("2019-20", "2021-22", "2022-23", "2023-24", "2024-25", "2025-26")):
    """Every U SPORTS player's season totals (all nationalities), with year of eligibility and earlier schools, for strength.py. 2020-21 was not played.
    One page per team per season, kept in data/raw/strength/usports; also the list of each season's games, which has the games against NCAA teams."""
    d = DATA / "raw" / "strength" / "usports"
    d.mkdir(parents=True, exist_ok=True)
    for y in seasons:
        urls = {f"games_{y}": f"{HOOPS}/seasongames.php?Gender=MBB&Season={y}"}
        urls |= {f"{y}_{re.sub('[^A-Za-z]', '', s)}": f"{HOOPS}/teamseason.php?Gender=MBB&Season={y}&Team={TEAMS.get(s, s)}" for s in schools.SITES}
        for n, u in urls.items():
            if not (d / f"{n}.html").exists():
                (d / f"{n}.html").write_text(page(u))
        print(f"  U SPORTS {y}: {len(list(d.glob(y + '_*')))} team pages", flush=True)


JOBS = {"usports_all": usports_all, "espn": espn, "usports": usports, "cebl": cebl, "europe": europe, "combine": combine, "bio": bio}
if __name__ == "__main__":
    for j in sys.argv[1:] or [j for j in JOBS if j != "usports_all"]:
        try:
            JOBS[j]()
        except Exception as e:  # noqa: BLE001 - the last saved file stays in use
            print(f"::warning::{j} failed ({type(e).__name__}: {str(e)[:200]})")
