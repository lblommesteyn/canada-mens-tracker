"""Who is on the site: every Canadian man in the NBA, G League, D-I and the open overseas leagues.

  NBA, NCAA   ESPN roster files (SportsDataverse): birth place in Canada.
  G League    the G League's own player index: country = Canada.
  Overseas    everyone in the overseas box scores (feeds.py) who is either listed as Canadian by a league
              (EuroLeague, EuroCup, ABA, Germany) or whose full name matches a known Canadian player: ESPN
              rosters from earlier seasons, or Wikidata (male basketball players with Canadian citizenship).
  U SPORTS    players whose school roster gives a Canadian hometown (rosters.py), or a known Canadian name.
  CEBL        last summer's players, matched to everyone above.
  By hand     data/extra.json   [{"name": ..., "hometown": ..., "pos": ...}] added to the known names
              data/exclude.json [names] never listed (same name as a Canadian, or plays for another country)
"""
import difflib
import io
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

import pandas as pd
import requests

import rosters as schools

ROOT = Path(__file__).parent
REL = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
UA = {"User-Agent": "mens-tracker/0.1"}
PROVINCES = {"ON", "PQ", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NF", "NL", "PE", "PEI", "YT", "NT", "NU"}
TAGS = {"NCAA": "espn_mens_college_basketball", "NBA": "espn_nba"}
SPARQL = """SELECT ?p ?pLabel ?dob WHERE { ?p wdt:P106 wd:Q3665646; wdt:P27 wd:Q16; wdt:P21 wd:Q6581097; wdt:P569 ?dob.
 FILTER(YEAR(?dob)>=1986) SERVICE wikibase:label { bd:serviceParam wikibase:language "en,mul,fr". } }"""


def key(name):
    s = unicodedata.normalize("NFKD", name.replace("ł", "l").replace("ø", "o")).encode("ascii", "ignore").decode().lower()
    toks = re.sub(r"[^a-z ]+", "", re.sub(r"[-.]", " ", s) if not re.match(r"^\w\.\w", s) else s.replace(".", "").replace("-", " ")).split()
    while len(toks) > 2 and toks[-1] in ("jr", "sr", "ii", "iii", "iv"):
        toks.pop()
    if len(toks) > 2:  # middle initials ("O'Shae J Brissett")
        toks = [toks[0]] + [t for t in toks[1:-1] if len(t) > 1] + [toks[-1]]
    return " ".join(toks)


def club_words(team):
    return {w for w in key(team).split() if len(w) >= 4 and w not in ("basket", "basketball", "club")}


def merge_names(feed_games, sure):
    """One player, several spellings: leagues print legal names ("Anthony Lawson" for A.J. Lawson, "Noah Arthur
    Kirkwood"). In another competition, the same club + same jersey number + same surname is the same player.
    Renames him everywhere to the spelling on the sure list; returns what was merged."""
    seen = {}  # (key) -> {(comp, team, no)}
    for gs in feed_games.values():
        for g in gs:
            for t in g["teams"]:
                for p in t["players"]:
                    seen.setdefault(key(p["name"]), {"name": p["name"], "at": set()})["at"].add((g["comp"], t["name"], p["no"]))
    rename = {}
    mine = sorted((k for k in seen if k in sure), key=lambda k: (not sure[k], len(k)))  # known names first, then the shortest
    for k in mine:
        if k in rename:
            continue
        last = k.split()[-1]
        for k2, v in seen.items():
            if k2 == k or k2 in rename or last not in k2 or (k2 in sure and sure[k2] and sure[k]):
                continue
            if any(c1 != c2 and n1 and n1 == n2 and club_words(t1) & club_words(t2) for c1, t1, n1 in seen[k]["at"] for c2, t2, n2 in v["at"]):
                rename[k2] = seen[k]["name"]
    for gs in feed_games.values():
        for g in gs:
            for t in g["teams"]:
                for p in t["players"]:
                    p["name"] = rename.get(key(p["name"]), p["name"])
    return rename


def load_json(name, default):
    p = ROOT / "data" / name
    return json.loads(p.read_text()) if p.exists() else default


def rosters(league, season):
    r = requests.get(f"{REL}/{TAGS[league]}_rosters/rosters_{season}.parquet", timeout=120)
    r.raise_for_status()
    return pd.read_parquet(io.BytesIO(r.content))


def canadian(df):
    c = df.birth_place_country.fillna("")
    return df[c.str.contains("Canada", case=False) | (df.birth_place_state.isin(PROVINCES) & ~c.isin(["USA", "Australia"]))]


def row(r, league):
    txt = lambda v: v if isinstance(v, str) else ""
    return {"name": r.display_name, "espn_id": int(float(r.athlete_id)), "level": league, "team": txt(r.team_display_name),
            "pos": txt(r.position_abbreviation), "jersey": str(r.jersey or "").replace(".0", ""), "height": txt(r.height),
            "hometown": ", ".join(x for x in (txt(r.birth_place_city), txt(r.birth_place_state)) if x), "photo_url": txt(r.headshot_href)}


def gleague_names():
    r = requests.get("https://stats.gleague.nba.com/stats/playerindex", params={"LeagueID": "20", "Season": "2026-27", "Historical": 0},
                     headers=UA, timeout=60).json()["resultSets"][0]
    out = {}
    for x in (dict(zip(r["headers"], v)) for v in r["rowSet"]):
        if x["COUNTRY"] == "Canada":
            out[key(f"{x['PLAYER_FIRST_NAME']} {x['PLAYER_LAST_NAME']}")] = x
    return out


def wikidata():
    """{key: name}; the last good answer is kept in case Wikidata is down."""
    f = ROOT / "data" / "wikidata.json"
    try:
        r = requests.get("https://query.wikidata.org/sparql", params={"query": SPARQL, "format": "json"}, headers=UA, timeout=90)
        r.raise_for_status()
        rows = r.json()["results"]["bindings"]
        f.write_text(json.dumps(sorted([x["pLabel"]["value"], x["dob"]["value"][:10], x["p"]["value"].rsplit("/", 1)[1]] for x in rows), ensure_ascii=False, indent=0))
    except Exception as e:  # noqa: BLE001
        print(f"  Wikidata unavailable ({type(e).__name__}), using the saved list")
    return {key(n): n for n, *_ in load_json("wikidata.json", [])}


def build(season, gl_box, feed_games, d1):
    """The player list. feed_games: {league: [games]} from feeds.collect(). d1: ESPN ids of D-I teams (ESPN's college
    rosters also hold D-II, D-III and NAIA schools that play a D-I team now and then)."""
    exclude = {key(x) for x in load_json("exclude.json", [])}
    pool, by_key, ids = [], {}, set()

    def add(p):
        k = key(p["name"])
        if k in exclude or p.get("espn_id") in ids:
            return
        pool.append(p)
        by_key.setdefault(k, p)
        if p.get("espn_id"):
            ids.add(p["espn_id"])

    known = {}  # key -> details for matching overseas box scores
    for lg in ("NBA", "NCAA"):
        for r in canadian(rosters(lg, season)).drop_duplicates("athlete_id").itertuples():
            if lg == "NBA" or int(r.team_id) in d1:
                add(row(r, lg))
    for yr in (season - 1, season - 2):
        for lg in ("NBA", "NCAA"):
            for r in canadian(rosters(lg, yr)).itertuples():
                known.setdefault(key(r.display_name), {**row(r, "Overseas"), "why": f"ESPN {lg} roster {yr}"})
    gl = gl_box.drop_duplicates("athlete_id")
    gl_ids = {key(n): int(i) for n, i in zip(gl.athlete_display_name, gl.athlete_id) if isinstance(n, str)}
    for k, x in gleague_names().items():
        name = f"{x['PLAYER_FIRST_NAME']} {x['PLAYER_LAST_NAME']}"
        eid = gl_ids.get(k)
        if k in by_key and (eid is None or by_key[k].get("espn_id") == eid):
            continue  # two-way player already on an NBA roster
        add({"name": name, "espn_id": eid, "level": "G League", "team": f"{x['TEAM_CITY']} {x['TEAM_NAME']}", "pos": (x["POSITION"] or "")[:1],
             "jersey": str(x["JERSEY_NUMBER"] or ""), "height": (x["HEIGHT"] or "").replace("-", "' ") + '"' if x["HEIGHT"] else "",
             "hometown": known.get(k, {}).get("hometown", ""), "photo_url": known.get(k, {}).get("photo_url", "")})
    for k, nm in wikidata().items():
        known.setdefault(k, {"name": nm, "why": "Wikidata"})
    for x in load_json("extra.json", []):
        known[key(x["name"])] = {**known.get(key(x["name"]), {}), **x, "why": "added by hand"}
    # the league's own nationality field first, then known names
    everything = feed_games
    feed_games = {lg: gs for lg, gs in feed_games.items() if lg not in ("CEBL", "U SPORTS")}
    flagged = {key(p["name"]): p["name"] for gs in feed_games.values() for g in gs for t in g["teams"] for p in t["players"] if p.get("can")}
    merged = merge_names(feed_games, {**{k: False for k in flagged}, **{k: True for k in known}})
    for k, nm in sorted(merged.items()):
        print(f"    same player: {k} = {nm}")
    flagged.update({key(merged[k]): merged[k] for k in list(flagged) if k in merged})
    overseas = {}
    for gs in feed_games.values():
        for g in gs:
            for t in g["teams"]:
                for p in t["players"]:
                    k = key(p["name"])
                    if k in exclude or not (k in flagged or k in known):
                        continue
                    o = overseas.setdefault(k, {"d": "", "teams": set()})
                    o["teams"].add(f"{t['name']} ({g['comp']})")
                    if g["d"] >= o["d"]:
                        o.update(d=g["d"], team=t["name"], comp=g["comp"], name=p["name"], photo=p.get("photo") or o.get("photo"), no=p["no"])
    report = []
    for k, o in sorted(overseas.items()):
        why = "league lists him as Canadian" if k in flagged else known[k]["why"]
        report.append([known.get(k, {}).get("name") or o["name"], why, sorted(o["teams"])])
        if k in by_key:
            continue
        info = known.get(k, {})
        add({"name": info.get("name") or o["name"], "level": "Overseas", "team": o["team"], "note": f"{o['team']} ({o['comp']})", "pos": info.get("pos", ""),
             "height": info.get("height", ""), "hometown": info.get("hometown", ""), "jersey": o["no"],
             "photo_url": info.get("photo_url") or o.get("photo") or "", "photo_alt": o.get("photo") or ""})
    # U SPORTS: kept apart from everyone else by id ("us"), because names repeat between levels
    homes = load_json("usports_rosters.json", {})
    home_of = {(sch, key(nm)): v for sch, ps in homes.items() for nm, v in ps.items()}
    for k, v in load_json("careers_usports.json", {}).items():  # the archive's own rosters, for anyone the school page misses
        if v.get("home"):
            home_of.setdefault(tuple(k.split("|", 1)), [v["home"], v.get("ht", "")])

    def home(team, name):
        """Roster line for a box score name; box scores misspell and shorten names, so look for one clear match on the same team."""
        k = key(name)
        if (team, k) in home_of:
            return home_of[(team, k)]
        near = [v for (t, k2), v in home_of.items() if t == team and (difflib.SequenceMatcher(None, k, k2).ratio() >= 0.8
                or (k.split()[-1] == k2.split()[-1] and k[:2] == k2[:2]) or set(k2.split()) <= set(k.split()))]
        return near[0] if len(near) == 1 else None
    us, nohome = {}, Counter()
    for g in everything.get("U SPORTS", []):
        for t in g["teams"]:
            for p in t["players"]:
                h = home(t["name"], p["name"])
                if key(p["name"]) in exclude or p["ref"] in us:
                    continue
                if not h:
                    nohome[t["name"]] += 1
                if (schools.is_canadian(h[0]) if h else key(p["name"]) in known and known[key(p["name"])]["why"] != "Wikidata"):
                    us[p["ref"]] = {"name": p["name"], "us": p["ref"], "level": "U SPORTS", "team": t["name"], "note": t["name"], "jersey": p["no"],
                                    "hometown": h[0] if h else "", "height": h[1] if h else "", "photo_url": h[2] if h and len(h) > 2 else ""}
    print("  U SPORTS player-games without a known hometown, by team:", dict(nohome.most_common()))
    us_by = {}
    for p in us.values():
        us_by.setdefault(key(p["name"]), []).append(p)
    apart = {key(x) for x in load_json("not_same_player.json", [])}  # a CEBL pro and a U SPORTS player who only share a name
    cebl = {}
    for g in everything.get("CEBL", []):
        for t in g["teams"]:
            for p in t["players"]:
                k = key(p["name"])
                if p["min"] > 0 and k not in exclude:
                    cebl[k] = (p, t["name"])
    for k, (p, team) in sorted(cebl.items()):
        if k in by_key:
            who = f"{by_key[k]['level']} {by_key[k]['team']}"
        elif len(us_by.get(k, [])) == 1 and k not in apart:
            us_by[k][0]["cebl"], who = True, f"U SPORTS {us_by[k][0]['team']}"
        elif k in known:
            info = known[k]
            add({"name": info.get("name") or p["name"], "level": "CEBL", "team": team, "note": f"{team} (CEBL 2026)", "pos": info.get("pos", ""), "height": info.get("height", ""),
                 "hometown": info.get("hometown", ""), "jersey": p["no"], "photo_url": info.get("photo_url", "")})
            who = known[k]["why"]
        else:
            continue
        report.append([p["name"], who, [f"{team} (CEBL 2026)"]])
    pool += us.values()
    for p in pool:
        if p.get("hometown"):
            p["hometown"] = schools.tidy_home(p["hometown"])
    # national team groups (data/groups.json): anyone not found above, e.g. born abroad or in a league without open data
    everyone = {}
    for lg in ("NBA", "NCAA"):
        for r in rosters(lg, season).itertuples():
            everyone.setdefault(key(r.display_name), []).append(row(r, lg))
    for nm in load_json("groups.json", {}).get("Senior pool", {}).get("players", []):
        k = key(nm)
        if k not in by_key:
            hit = [x for x in everyone.get(k, []) if x["level"] == "NBA"] or (everyone.get(k, []) if len(everyone.get(k, [])) == 1 else [])
            add(hit[0] if hit else {"name": known.get(k, {}).get("name") or nm, "level": "Overseas", "team": "", "note": "In the national team pool. No games in the leagues covered here.", "photo_url": known.get(k, {}).get("photo_url", "")})
    (ROOT / "data" / "overseas_matches.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    (ROOT / "data" / "players.json").write_text(json.dumps(pool, ensure_ascii=False, indent=1))
    print(f"  players: {len(pool)}", dict(Counter(p["level"] for p in pool)))
    return pool
