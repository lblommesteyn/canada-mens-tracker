"""Adds what the box scores don't have: position, birth date, height, weight, Draft Combine measurements, career history,
percentiles against everyone in the same league, national team groups.

Height and weight come from the most recent source that has them, and the page says which:
current team -> last two ESPN rosters -> ESPN player profile -> league registrations (EuroLeague, G League) ->
NBA / G League history -> U SPORTS archive (also for pros who played there) -> Draft Combine -> Wikidata."""
import json
import re
import time
from collections import defaultdict
from pathlib import Path

import pandas as pd
import requests

import rosters as schools
from players import UA, key, load_json

DATA = Path(__file__).parent / "data"


def inches(v):
    """6' 5", 6-5, 6'5, 1.96 m, 196 cm or a number of inches -> inches."""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return round(float(v), 1) if 60 <= v <= 96 else None
    s = str(v).replace("’", "'").replace("′", "'").replace("″", '"').replace(",", ".")
    m = re.match(r"\s*(\d)\s*(?:'|-|ft)\s*(\d{1,2}(?:\.\d+)?)?", s)
    if m:
        return int(m[1]) * 12 + float(m[2] or 0)
    m = re.match(r"\s*(\d{3})\s*(?:cm)?\s*$", s) or re.match(r"\s*([12]\.\d{1,2})\s*m?", s)
    if m:
        x = float(m[1])
        return round((x if x > 3 else x * 100) / 2.54, 1)
    return None


def cached_json(name, fetch, days=30):
    f = DATA / name
    if f.exists() and time.time() - f.stat().st_mtime < days * 86400:
        return json.loads(f.read_text())
    try:
        out = fetch()
        f.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
        return out
    except Exception as e:  # noqa: BLE001
        print(f"  {name}: {type(e).__name__}, using the saved copy")
        return json.loads(f.read_text()) if f.exists() else {}


def nba_history():
    """Everyone who has been in the NBA or G League and is listed as Canadian: height, weight, position, last season."""
    out = {}
    for league in ("20", "00"):
        r = requests.get("https://stats.gleague.nba.com/stats/playerindex", params={"LeagueID": league, "Season": "2026-27", "Historical": 1}, headers=UA, timeout=90)
        rs = r.json()["resultSets"][0]
        for x in (dict(zip(rs["headers"], v)) for v in rs["rowSet"]):
            if x.get("COUNTRY") == "Canada" and x.get("HEIGHT"):
                out[key(f"{x['PLAYER_FIRST_NAME']} {x['PLAYER_LAST_NAME']}")] = [x["HEIGHT"], x["WEIGHT"], (x["POSITION"] or "")[:1], x.get("TO_YEAR")]
    return out


def espn_profile(eid, cache):
    k = str(eid)
    if k not in cache:
        cache[k] = {}
        for lg in ("mens-college-basketball", "nba"):
            try:
                a = requests.get(f"https://site.api.espn.com/apis/common/v3/sports/basketball/{lg}/athletes/{eid}", timeout=20).json().get("athlete", {})
            except Exception:  # noqa: BLE001
                continue
            if a.get("displayHeight") or a.get("displayDOB"):
                cache[k] = {"ht": a.get("displayHeight"), "wt": a.get("displayWeight"), "dob": a.get("displayDOB"), "home": a.get("displayBirthPlace")}
                break
        time.sleep(0.1)
    return cache[k]


def iso(d):
    """ESPN profiles write birth dates day first: 7/11/1997 is 7 November."""
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(d or ""))
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else (str(d)[:10] if re.match(r"\d{4}-\d\d-\d\d", str(d or "")) else "")


def find_espn(name, cache):
    """ESPN id of a pro who once played in the NCAA, NBA or G League: exact name and a Canadian birthplace."""
    k = key(name)
    if k not in cache:
        cache[k] = None
        try:
            j = requests.get("https://site.web.api.espn.com/apis/search/v2", params={"query": name, "limit": 10, "type": "player"}, timeout=20).json()
            ids = [m[1] for x in j.get("results", []) for c in x.get("contents", []) if key(c.get("displayName") or "") == k and (m := re.search(r"s:40~l:\d+~a:(\d+)", c.get("uid") or ""))]
            for i in ids[:3]:
                a = requests.get(f"https://site.api.espn.com/apis/common/v3/sports/basketball/mens-college-basketball/athletes/{i}", timeout=20).json().get("athlete", {})
                if re.search(r", (ON|PQ|QC|BC|AB|MB|SK|NS|NB|NF|NL|PE|PEI)$|Canada", a.get("displayBirthPlace") or ""):
                    cache[k] = int(i)
                    break
        except Exception:  # noqa: BLE001
            del cache[k]
            return None
        time.sleep(0.2)
    return cache[k]


def archive_person(name, cache):
    """Height from the U SPORTS archive for a pro who once played there (usportshoops.ca/history person pages)."""
    k = key(name)
    if k not in cache:
        toks = k.split()
        try:
            t = requests.get(f"https://usportshoops.ca/history/person.php?Gender=MBB&Person={toks[-1]}-{'-'.join(toks[:-1])}", headers=UA, timeout=40).text
        except requests.RequestException:
            return None
        time.sleep(1.5)
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))
        m, y = re.search(r"(?:Guard|Forward|Post|Wing|Centre|Center)\s+(\d-\d{1,2})\b", txt), re.findall(r"\b(20\d\d-\d\d) MBB-", txt)
        cache[k] = [m[1], y[-1] if y else ""] if m else None
    return cache[k]


def run(pool, season, rosters):
    """rosters: {(league, season): ESPN roster frame}. Adds ht, wt, dob, pos, cls, combine, career to each player."""
    bio, comb = load_json("bio.json", {}), load_json("combine.json", {})
    hist = cached_json("nba_history.json", nba_history)
    us = load_json("careers_usports.json", {})
    us_any = defaultdict(list)
    for k, v in us.items():
        us_any[k.split("|", 1)[1]].append(v)
    cebl, europe = load_json("careers_cebl.json", {}), load_json("careers_europe.json", {})
    espn_car = load_json("careers_espn.json", {})
    prof, arch = load_json("espn_profiles.json", {}), load_json("archive_heights.json", {})
    found = load_json("espn_found.json", {})
    by_hand = {key(n): v for n, v in load_json("measurables_by_hand.json", {}).items()}
    by_id, by_name = {}, defaultdict(list)
    for (lg, yr), df in sorted(rosters.items(), key=lambda x: -x[0][1]):
        for r in df.itertuples():
            rec = (lg, yr, r)
            by_id.setdefault(int(float(r.athlete_id)), []).append(rec)
            if "Canada" in str(r.birth_place_country):
                by_name[key(r.display_name)].append(rec)
    src = defaultdict(int)
    for p in pool:
        k, own = key(p["name"]), p.get("us")
        hts, wts = [], []

        def add(h, w, label):
            if inches(h):
                hts.append((inches(h), label))
            w = re.search(r"\d{3}", str(w or ""))
            if w and 130 <= int(w[0]) <= 360:
                wts.append((int(w[0]), label))
        hand = by_hand.get(k) if not own else None
        if hand:
            add(hand.get("ht"), hand.get("wt"), hand.get("src", "added by hand"))
            p["dob"], p["pos"] = hand.get("dob") or p.get("dob", ""), p.get("pos") or hand.get("pos", "")
        add(p.get("height"), None, "current team")
        a = us.get(f"{p['team']}|{k}") if own else None
        if a:
            add(a["ht"], None, "U SPORTS 2026-27")
            p["pos"], p["elig"] = p.get("pos") or a["pos"], a["elig"]
        m = re.search(r"/players/full/(\d+)\.png", p.get("photo_url") or "")
        eid = p.get("espn_id") or (int(m[1]) if m else None)
        if not eid and not own:
            eid = find_espn(p["name"], found)
            if eid and not p.get("photo_url"):
                p["photo_url"] = f"https://a.espncdn.com/i/headshots/mens-college-basketball/players/full/{eid}.png"
        recs = by_id.get(eid, []) if eid else ([] if own else by_name.get(k, []))
        for lg, yr, r in recs:
            add(r.height, r.weight, f"{lg} {yr - 1}-{str(yr)[2:]}")
            p["dob"] = p.get("dob") or iso(r.date_of_birth if isinstance(r.date_of_birth, str) else "")
            if lg == "NCAA" and yr == season and isinstance(r.experience_display_value, str):
                p["cls"] = r.experience_display_value
        b = bio.get(k, {}) if not own else {}
        if not own:  # names repeat between levels, so name-only sources are never used for U SPORTS players
            if eid and not (hts and wts and p.get("dob")):
                e = espn_profile(eid, prof)
                add(e.get("ht"), e.get("wt"), "ESPN profile")
                p["dob"] = p.get("dob") or iso(e.get("dob"))
                p["hometown"] = p.get("hometown") or schools.tidy_home(e.get("home") or "")
            h = hist.get(k)
            if h:
                add(h[0], h[1], f"NBA / G League records {h[3] or ''}".strip())
                p["pos"] = p.get("pos") or h[2]
            c = comb.get(k)
            if c and (p["level"] in ("NBA", "G League") or h or k in bio or recs):
                p["combine"] = c
            add(b.get("ht"), b.get("wt"), "league registration or Wikidata")
            if len(us_any.get(k, [])) == 0 and p["level"] in ("CEBL", "Overseas") and not hts:
                x = archive_person(p["name"], arch)
                if x:
                    add(x[0], None, f"U SPORTS {x[1]}")
            if c and p.get("combine"):
                add(c.get("ht"), c.get("wt"), f"Draft Combine {c['year']}")
            p["dob"] = p.get("dob") or b.get("dob", "")
            p["pos"] = p.get("pos") or b.get("pos", "")
        if hts:
            p["ht"], p["ht_src"] = hts[0]
        if wts:
            p["wt"], p["wt_src"] = wts[0]
        src[p.get("ht_src", "none").split(" 20")[0]] += 1
        p["pos"] = {"PG": "G", "SG": "G", "SF": "F", "PF": "F"}.get((p.get("pos") or "").upper(), (p.get("pos") or "")[:1].upper())
        p["career"] = list(a["seasons"]) if a else []
        if not own:
            p["career"] += (espn_car.get(str(eid)) if eid and str(eid) in espn_car else espn_car.get("nba:" + k, [])) + cebl.get(k, []) + europe.get(k, [])
            if p["level"] in ("CEBL", "Overseas") and len(us_any.get(k, [])) == 1:
                p["career"] += us_any[k][0]["seasons"]
        elif p.get("cebl"):
            p["career"] += cebl.get(k, [])
        p["career"].sort(key=lambda s: s["y"], reverse=True)
    (DATA / "espn_found.json").write_text(json.dumps(found))
    (DATA / "espn_profiles.json").write_text(json.dumps(prof))
    (DATA / "archive_heights.json").write_text(json.dumps(arch))
    n = len(pool)
    print(f"  measurables: height {sum('ht' in p for p in pool)}/{n}, weight {sum('wt' in p for p in pool)}/{n}, birth date {sum(bool(p.get('dob')) for p in pool)}/{n}, "
          f"position {sum(bool(p.get('pos')) for p in pool)}/{n}, combine {sum('combine' in p for p in pool)}")
    print("  height sources:", dict(src))


# ---------------------------------------------------------------- percentiles
METRICS = [("pts", "Points", 1), ("ts", "True shooting", 1), ("tp", "3-point %", 1), ("tpar", "3-point attempt rate", 1), ("ftr", "Free throw rate", 1), ("ast", "Assists", 1),
           ("tov", "Turnovers (fewer is better)", 0), ("oreb", "Offensive rebounds", 1), ("dreb", "Defensive rebounds", 1), ("stl", "Steals", 1), ("blk", "Blocks", 1)]


def regulars(t):
    """10+ minutes a game and at least a quarter of the league's most games."""
    return t[(t["min"] / t.gp >= 10) & (t.gp >= max(3, t.gp.max() / 4))].copy()


def league_ranges(lines):
    """{season key: {"n", "game": {stat: [1st percentile, median, 99th]}, "36": {...}}} over the league's regulars: the axes on the Compare page."""
    out = {}
    for skey, t in lines.groupby("skey"):
        t = regulars(t)
        if len(t) < 40:
            continue
        shoot = {"fg": (100 * t.fgm / t.fga).where(t.fga >= 3 * t.gp), "tp": (100 * t.tpm / t.tpa).where(t.tpa >= 1.5 * t.gp), "ft": (100 * t.ftm / t.fta).where(t.fta >= t.gp),
                 "ts": (50 * t.pts / (t.fga + 0.44 * t.fta)).where(t.fga >= 3 * t.gp), "gp": t.gp, "mpg": t["min"] / t.gp}
        out[skey] = {"n": len(t)}
        for rate, by in (("game", 1 / t.gp), ("36", 36 / t["min"])):
            v = {k: t[c] * by for k, c in (("ppg", "pts"), ("rpg", "reb"), ("apg", "ast"), ("spg", "stl"), ("bpg", "blk"), ("tpg", "tov"), ("tpa", "tpa"))} | shoot
            out[skey][rate] = {k: [round(float(x), 1) for x in s.quantile([.01, .5, .99])] for k, s in v.items() if s.notna().sum() >= 20}
    return out


def league_percentiles(lines):
    """lines: frame with id, skey, gp and season totals for EVERY player in each league season.
    Counting stats are per 36 minutes. Peers: 10+ minutes a game and at least a quarter of the league's most games."""
    out = {}
    for skey, t in lines.groupby("skey"):
        t = regulars(t)
        if len(t) < 40:
            continue
        per = 36 / t["min"]
        v = pd.DataFrame({"pts": t.pts * per, "ast": t.ast * per, "tov": t.tov * per, "oreb": t.oreb * per, "dreb": (t.reb - t.oreb) * per, "stl": t.stl * per, "blk": t.blk * per,
                          "ts": (50 * t.pts / (t.fga + 0.44 * t.fta)).where(t.fga >= 3 * t.gp), "tp": (100 * t.tpm / t.tpa).where(t.tpa >= 1.5 * t.gp),
                          "tpar": (100 * t.tpa / t.fga).where(t.fga >= 3 * t.gp), "ftr": (100 * t.fta / t.fga).where(t.fga >= 3 * t.gp)})
        r = v.rank(pct=True) * 100
        for k, _, hi in METRICS:
            if not hi:
                r[k] = 100 - r[k]
        for pid, row, pc in zip(t.id, v.itertuples(index=False), r.itertuples(index=False)):
            out[(pid, skey)] = {"n": len(t), "m": {k: [round(float(getattr(row, k)), 1), int(round(getattr(pc, k)))] for k, *_ in METRICS if pd.notna(getattr(row, k))}}
    return out
