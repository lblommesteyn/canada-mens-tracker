"""Box scores from open league feeds: no key, no login, no bot-wall workarounds.

Every collector returns finished games in one shape:
  {"id", "d": "YYYY-MM-DD", "comp", "teams": [home, away]}
  team   = {"name", "logo", "score", "players": [...]}
  player = {"name", "no", "st", "min", "pts", "reb", "oreb", "ast", "stl", "blk", "tov", "pf", "fgm", "fga",
            "tpm", "tpa", "ftm", "fta", "can" (True when the league lists him as Canadian), "photo", "shots"}
Finished games are cached in data/raw/games/, so a daily run only downloads new ones.
"""
import datetime as dt
import html as htmlmod
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).parent
CACHE = ROOT / "data" / "raw" / "games"
SEASON = "2026-27"
START = "2026-08-01"
CEBL = "CEBL 2026"  # summer league: its own season, shown in its own tab


def season_key(comp):
    return f"CEBL|{comp[5:]}" if comp.startswith("CEBL") else f"{comp}|{SEASON}"

TODAY = dt.datetime.now(ZoneInfo("America/Toronto")).date()
UA = {"User-Agent": "mens-tracker/0.1"}


def get(url, tries=4, **kw):
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=60, **kw)
            if r.status_code < 500 and r.status_code != 429:
                break
            if r.status_code == 429:
                time.sleep(min(600, int(r.headers.get("Retry-After") or 0) + 2 or 30 * (i + 1)))
        except requests.RequestException:
            if i == tries - 1:
                raise
        time.sleep(2 * (i + 1))
    r.raise_for_status()
    r.encoding = "utf-8"
    return r


def cached(league, gid, fetch):
    p = CACHE / league / f"{gid}.json"
    if p.exists():
        return json.loads(p.read_text())
    g = fetch()
    time.sleep(0.25)
    if g:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(g, ensure_ascii=False))
    return g


def many(league, ids, fetch, workers=3):
    """fetch(id) for each id, a few at a time; one bad game never stops the league."""
    def one(i):
        try:
            return cached(league, i, lambda: fetch(i))
        except Exception as e:  # noqa: BLE001
            print(f"    {league} game {i}: {type(e).__name__}: {str(e)[:100]}")
    with ThreadPoolExecutor(workers) as ex:
        return [g for g in ex.map(one, ids) if g]


def n(v):
    try:
        return int(round(float(v or 0)))
    except (TypeError, ValueError):
        return 0


def mins(v):
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r"\s*(\d+):(\d+)", str(v or ""))
    return int(m[1]) + int(m[2]) / 60 if m else 0.0


def player(name, no, st, minutes, **s):
    p = {"name": " ".join(str(name).split()), "no": str(no if no is not None else "").strip(), "st": None if st is None else bool(st),
         "min": n(minutes) if minutes >= 1 else (1 if minutes > 0 else 0)}
    for k in ("pts", "reb", "oreb", "ast", "stl", "blk", "tov", "pf", "fgm", "fga", "tpm", "tpa", "ftm", "fta"):
        p[k] = n(s.get(k))
    for k in ("can", "photo", "shots", "ref"):
        if s.get(k):
            p[k] = s[k]
    return p


def rsc(html):
    """Data a Next.js page ships inside itself."""
    return "".join(json.loads('"' + x + '"') for x in re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html))


def decode_at(text, i):
    return json.JSONDecoder(strict=False).raw_decode(text, i)[0]


def after(text, marker, start=0):
    i = text.index(marker, start)
    return decode_at(text, i + len(marker))


def local_day(iso, tz):
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ZoneInfo(tz)).date().isoformat()


# ---------------------------------------------------------------- EuroLeague / EuroCup
EL = "https://api-live.euroleague.net/v2/competitions"


def euroleague(code, comp):
    season = f"{code}2026"
    games = [g for g in get(f"{EL}/{code}/seasons/{season}/games").json()["data"] if g.get("played")]
    by = {str(g["gameCode"]): g for g in games}

    def fetch(gid):
        g = by[gid]
        s = get(f"{EL}/{code}/seasons/{season}/games/{gid}/stats").json()
        shots = {}
        try:
            for r in get(f"https://live.euroleague.net/api/Points?gamecode={gid}&seasoncode={season}").json().get("Rows") or []:
                if r["ID_ACTION"].startswith("FT") or r.get("COORD_X") is None:
                    continue
                pid = r["ID_PLAYER"].strip().lstrip("P")  # cm from the rim: x across, y away from the baseline
                shots.setdefault(pid, []).append([round(25 + r["COORD_X"] / 30.48, 1), round(r["COORD_Y"] / 30.48, 1),
                                                  int(r["ID_ACTION"] in ("2FGM", "3FGM", "LAYUPMD", "DUNK"))])
        except Exception:  # noqa: BLE001 - shot locations are a bonus
            pass
        teams = []
        for side in ("local", "road"):
            ps = []
            for x in s[side]["players"]:
                who, st = x["player"]["person"], x["stats"]
                last, _, first = who["name"].partition(",")
                nat = {(who.get(k) or {}).get("code") for k in ("country", "birthCountry")}
                ps.append(player(f"{first.strip()} {last.strip()}".title(), x["player"].get("dorsal"), st.get("startFive"),
                                 (st.get("timePlayed") or 0) / 60, pts=st["points"], reb=st["totalRebounds"],
                                 oreb=st["offensiveRebounds"], ast=st["assistances"], stl=st["steals"], blk=st["blocksFavour"],
                                 tov=st["turnovers"], pf=st["foulsCommited"], fgm=st["fieldGoalsMade2"] + st["fieldGoalsMade3"],
                                 fga=st["fieldGoalsAttempted2"] + st["fieldGoalsAttempted3"], tpm=st["fieldGoalsMade3"],
                                 tpa=st["fieldGoalsAttempted3"], ftm=st["freeThrowsMade"], fta=st["freeThrowsAttempted"],
                                 can="CAN" in nat, photo=(x["player"].get("images") or {}).get("headshot"),
                                 shots=shots.get(who["code"])))
            c = g[side]["club"]
            teams.append({"name": c["name"], "logo": (c.get("images") or {}).get("crest"), "score": g[side]["score"], "players": ps})
        return {"id": gid, "d": g["localDate"][:10], "comp": comp, "teams": teams}
    return many(f"euroleague_{code}", list(by), fetch, workers=1)


# ---------------------------------------------------------------- Spain ACB
def acb():
    t = rsc(get("https://acb.com/es/liga/calendario").text)
    ids = sorted(set(re.findall(r'"id":(\d+),"homeTeam":"[^"]*","awayTeam":"[^"]*","homeTeamScore":\d+,"awayTeamScore":\d+,'
                                r'"startDateTime":"[^"]*","matchStatus":"FINALIZED"', t)))

    def fetch(gid):
        x = rsc(get(f"https://live.acb.com/partidos/p-{gid}/estadisticas").text)
        h = after(x, '"initialMatchHeader":')
        box = {b["team"]["id"]: b for b in after(x, '"teamBoxscores":')}
        rows = {side: next(q for q in box[h["teams"][side]["id"]]["statsByPeriods"] if q["quarter"] == 0)["stats"]["players"]
                for side in ("home", "away")}  # quarter 0 = whole game
        teams = []
        for side, score in (("home", "currentHomeScore"), ("away", "currentAwayScore")):
            ps = []
            for r in rows[side]:
                w = r["player"]
                ps.append(player(f"{w['firstName']} {w['lastName']}", w.get("shirtNumber"), r.get("isStarted"), mins(r.get("playTime")),
                                 pts=r["points"], reb=r["totalRebounds"], oreb=r["offRebounds"], ast=r["assists"], stl=r["steals"],
                                 blk=r["blocks"], tov=r["turnovers"], pf=r["personalFouls"],
                                 fgm=r["twoPointersMade"] + r["threePointersMade"],
                                 fga=r["twoPointersAttempted"] + r["threePointersAttempted"], tpm=r["threePointersMade"],
                                 tpa=r["threePointersAttempted"], ftm=r["freeThrowsMade"], fta=r["freeThrowsAttempted"],
                                 photo=w.get("headshotImageNoBackgroundUrl") or w.get("headshotImageUrl")))
            tm = h["teams"][side]
            teams.append({"name": tm["fullName"], "logo": tm["logo"], "score": h[score], "players": ps})
        return {"id": gid, "d": local_day(h["start"], "Europe/Madrid"), "comp": "Spain ACB", "teams": teams}
    return many("acb", ids, fetch)


# ---------------------------------------------------------------- Italy LBA
def lba_page(url):
    t = get(url).text
    return json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S)[1])["props"]["pageProps"]


def lba():
    # each game page lists both teams' earlier games, so walking back from the newest reaches all of them
    todo = {int(i) for i in re.findall(r"/game/(\d+)/", get("https://www.legabasket.it/").text)}
    seen, games = set(), []

    def fetch(gid):
        d = lba_page(f"https://www.legabasket.it/game/{gid}/x")["game"]
        m, s = d["match"], d.get("scores") or {}
        prev = sorted({p["match_id"] for p in d.get("prev_matches") or [] if p["match_datetime"][:10] >= START})
        if m["match_datetime"][:10] < START or not (s.get("ht") or {}).get("rows") or str(m["game_status"]) != "2":
            return {"id": gid, "skip": True, "prev": prev, "d": m["match_datetime"][:10]}
        logo = lambda k: f"https://www.legabasket.it/_next/image?url=https%3A%2F%2Fdata.legabasket.it%2F{k}&w=256&q=75"
        teams = []
        for side, tk, name, score in (("ht", "home_logo_key", "h_team_name", "home_final_score"),
                                      ("vt", "visitor_logo_key", "v_team_name", "visitor_final_score")):
            ps = [player(f"{r['player_name']} {r['player_surname'].title()}", r["player_num"], str(r["sf"]) == "1", (r.get("sec") or 0) / 60,
                         pts=r["pun"], reb=r["rimbalzi_t"], oreb=r["rimbalzi_o"], ast=r["ass"], stl=r["palle_r"], blk=r["stoppate_dat"],
                         tov=r["palle_p"], pf=r["falli_c"], fgm=r["t2_r"] + r["t3_r"], fga=r["t2_t"] + r["t3_t"], tpm=r["t3_r"],
                         tpa=r["t3_t"], ftm=r["tl_r"], fta=r["tl_t"]) for r in s[side]["rows"]]
            teams.append({"name": m[name], "logo": None, "score": m[score], "players": ps})
        return {"id": gid, "d": m["match_datetime"][:10], "comp": "Italy LBA", "teams": teams, "prev": prev}
    while todo:
        batch, todo = sorted(todo), set()
        seen |= set(batch)
        for gid in batch:
            p = CACHE / "lba" / f"{gid}.json"  # a game seen before it was played must be read again
            if p.exists() and json.loads(p.read_text()).get("skip"):
                p.unlink()
        for g in many("lba", batch, fetch):
            todo |= set(g.get("prev", [])) - seen
            if not g.get("skip"):
                games.append(g)
    return games


# ---------------------------------------------------------------- Poland PLK
def plk():
    t = rsc(get("https://plk.pl/terminarz").text)
    by = {}
    for m in re.finditer(r'\{"id":"(\d+)","seasonId":"\d+","league"', t):
        g = decode_at(t, m.start())
        if g.get("isFinished") and (g.get("resultHome") or 0) > 0:
            by[g["id"]] = g

    def fetch(gid):
        g = by[gid]
        x = rsc(get(f"https://plk.pl/mecz/{gid}/{g['slug']}").text)
        stats, who, sides = {}, {}, []
        for m in re.finditer(r'"playersStatistics":(?=\[)', x):
            stats.update({r["playerId"]: r for r in decode_at(x, m.end())})
        for m in re.finditer(r'"players":(?=\[\{"id":\d+,"firstName")', x):
            ps = decode_at(x, m.end())
            if [p["id"] for p in ps] not in sides:
                sides.append([p["id"] for p in ps])
            who.update({p["id"]: p for p in ps})
        total = lambda ids: sum(stats[i]["points"] for i in ids if i in stats)
        if total(sides[0]) == g["resultGuest"] and total(sides[1]) == g["resultHome"]:
            sides = sides[1::-1]
        teams = []
        for tm, score, ids_ in ((g["homeTeam"], g["resultHome"], sides[0]), (g["guestTeam"], g["resultGuest"], sides[1])):
            ps = [player(f"{who[i]['firstName']} {who[i]['lastName']}", who[i].get("shirtNumber"), s["isStart5"], s["playTimeSeconds"] / 60,
                         pts=s["points"], reb=s["reboundsTotal"], oreb=s["reboundsOffensive"], ast=s["assists"], stl=s["steals"], blk=s["blocks"],
                         tov=s["turnovers"], pf=s["foulsPersonal"], fgm=s["madeTwoThreePts"], fga=s["attemptTwoThreePts"], tpm=s["madeThreePts"],
                         tpa=s["attemptThreePts"], ftm=s["madeFreeThrowPts"], fta=s["attemptFreeThrowPts"], photo=who[i].get("photoUrl"))
                  for i in ids_ if (s := stats.get(i))]
            teams.append({"name": tm["name"], "logo": tm.get("logoUrl"), "score": score, "players": ps})
        return {"id": gid, "d": g["dateLocal"][:10], "comp": "Poland PLK", "teams": teams}
    return many("plk", list(by), fetch)


# ---------------------------------------------------------------- Germany BBL
def bbl():
    """The site has no full game list, so each game number of the season is read once; unplayed games are kept
    with their date and read again only after it has passed. Players' nationalities come from their profile pages."""
    base, sched_file = "https://www.easycredit-bbl.de", CACHE / "bbl_schedule.json"
    nd = lambda u, tries=4: json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', get(u, tries).text, re.S)[1])["props"]["pageProps"]
    sched = json.loads(sched_file.read_text()) if sched_file.exists() else {}
    now = dt.datetime.now(dt.timezone.utc).isoformat()

    def fetch(gid):
        try:
            d = nd(f"{base}/spiele/{gid}")
        except requests.HTTPError as e:
            if e.response.status_code in (400, 404):  # no such game: don't ask again
                sched[str(gid)] = "2099"
                return None
            raise
        g = d["initialGameData"]
        if g["seasonId"] != 2026:
            sched[str(gid)] = "2099"
            return None
        if g["status"] != "OFFICIAL":
            sched[str(gid)] = g["scheduledTime"] or "2099"
            return None
        st = d["initialGameStats"]
        shots = {}
        for a in st.get("actions") or []:  # 280 units = 15 m court width, measured from the baseline
            if a.get("type") in ("TWO_POINT_THROW", "THREE_POINT_THROW") and a.get("seasonPlayerId"):
                c = a["coordinates"]
                shots.setdefault(a["seasonPlayerId"], []).append(
                    [round(25 + (c["x"] - 140) / 18.667 * 3.281, 1), round((c["y"] / 18.667 - 1.575) * 3.281, 1), int(a["isSuccessful"])])
        teams = []
        for side in ("homeTeam", "guestTeam"):
            ps = []
            for r in st[side]["playerStats"]:
                w = r["seasonPlayer"]
                ps.append(player(f"{w['firstName']} {w['lastName']}", w.get("shirtNumber"), r["isStartingFive"], (r["secondsPlayed"] or 0) / 60, pts=r["points"],
                                 reb=r["totalRebounds"], oreb=r["offensiveRebounds"], ast=r["assists"], stl=r["steals"], blk=r["blocks"],
                                 tov=r["turnovers"], pf=r["foulsCommitted"], fgm=r["fieldGoalsMade"], fga=r["fieldGoalsAttempted"],
                                 tpm=r["threePointShotsMade"], tpa=r["threePointShotsAttempted"], ftm=r["freeThrowsMade"],
                                 fta=r["freeThrowsAttempted"], photo=w.get("imageUrl"), shots=shots.get(w["id"]), ref=w["id"]))
            teams.append({"name": g[side]["name"], "logo": g[side]["logoUrl"], "score": g["result"][f"{side}FinalScore"], "players": ps})
        return {"id": gid, "d": local_day(g["scheduledTime"], "Europe/Berlin"), "comp": "Germany BBL" if g["competition"] == "BBL" else "Germany Cup", "teams": teams}
    ids = [i for i in range(2006700, 2007060) if sched.get(str(i), "") < now]
    games = many("bbl", ids, fetch, workers=2)
    CACHE.mkdir(parents=True, exist_ok=True)
    sched_file.write_text(json.dumps(sched))
    refs = sorted({p["ref"] for g in games for t in g["teams"] for p in t["players"]})

    def nat(ref):
        p = next(v for v in nd(f"{base}/spieler/{ref}", 1).values() if isinstance(v, dict) and "nationalities" in json.dumps(v)[:4000])
        return {"nat": re.search(r'"nationalities": (\[[^\]]*\])', json.dumps(p))[1]}
    nats = {}
    for ref in refs:
        try:
            nats[ref] = cached("bbl_players", ref, lambda: nat(ref))["nat"]
        except requests.HTTPError:  # no profile page (cup opponents from lower leagues)
            nats[ref] = cached("bbl_players", ref, lambda: {"nat": "[]"})["nat"]
        except Exception:  # noqa: BLE001
            continue
    for g in games:
        for t in g["teams"]:
            for p in t["players"]:
                if '"CA"' in nats.get(p["ref"], ""):
                    p["can"] = True
    return games


# ---------------------------------------------------------------- ABA League (Adriatic)
def aba():
    base = "https://www.aba-liga.com"
    roster = get(f"{base}/players.php").text
    can = set(re.findall(r"<a href='/player/(\d+)/26/1/[^>]*>[^<]*</a></td>(?:<td>[^<]*</td>){6}<td>CAN</td>", roster))
    names = {i: htmlmod.unescape(nm) for i, nm in re.findall(r"<a href='/player/(\d+)/26/1/[^>]*>([^<]*)</a>", roster)}
    by = {}
    for row in re.findall(r"<tr>.*?</tr>", get(f"{base}/calendar/26/1/").text, re.S):  # finished games show a score
        m = re.search(r"/match/(\d+)/26/1/", row)
        nm = re.search(r'class="hidden-xs">.*?<a[^>]*>(.*?)<span>:</span>(.*?)</a>', row, re.S)
        sc = re.search(r'class="scoretable">\s*<a[^>]*>\s*(\d+)\s*:\s*(\d+)', row)
        d = re.search(r"(\d\d)\.(\d\d)\.(\d{4})", row)
        if m and nm and sc and d and int(sc[1]) + int(sc[2]) > 0:
            by[m[1]] = (f"{d[3]}-{d[2]}-{d[1]}", nm[1].strip(), nm[2].strip(), int(sc[1]), int(sc[2]))

    def fetch(gid):
        t = get(f"{base}/match/{gid}/26/1/Boxscore").text
        tables = [x for x in re.findall(r"<table[^>]*match_boxscore_team_table[^>]*>.*?</table>", t, re.S) if "/player/" in x]
        if len(tables) < 2:
            raise ValueError("no box score")
        day, hn, an, hs, as_ = by[gid]
        teams = []
        for tb, name, score in ((tables[0], hn, hs), (tables[1], an, as_)):
            ps = []
            for row in re.findall(r"<tr.*?</tr>", tb, re.S):
                m = re.search(r"/player/(\d+)/", row)
                if not m:
                    continue
                c = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
                if len(c) < 25:
                    continue
                ps.append(player(names.get(m[1], c[1]), c[0], "*" in c[1], mins(c[2]), pts=c[3], fgm=n(c[5]) + n(c[8]), fga=n(c[6]) + n(c[9]),
                                 tpm=c[8], tpa=c[9], ftm=c[11], fta=c[12], oreb=c[15], reb=c[16], ast=c[17], stl=c[18], tov=c[19],
                                 blk=c[20], pf=c[22], can=m[1] in can))
            teams.append({"name": htmlmod.unescape(name), "logo": None, "score": score, "players": ps})
        return {"id": gid, "d": day, "comp": "ABA League", "teams": teams}
    return many("aba", list(by), fetch)


# ---------------------------------------------------------------- Mexico LNBP
def lnbp():
    t = rsc(get("https://www.lnbp.mx/calendario").text)
    gs = [g for g in after(t, '"games":') if g["status"] == "closed" and (g["home_score"] or 0) > 0]
    by = {}
    for g in gs:
        d = local_day(g["scheduled_at"], "America/Mexico_City")
        by[f"{d}-{g['home_alias']}-vs-{g['away_alias']}".lower()] = (g, d)

    def fetch(gid):
        g, d = by[gid]
        x = rsc(get(f"https://www.lnbp.mx/partido/{gid}").text)
        lists = []
        for m in re.finditer(r'"players":(?=\[\{"id")', x):
            v = decode_at(x, m.end())
            if v and "minutes" in v[0] and v not in lists:
                lists.append(v)
        score = {sum(n(p["pts"]) for p in v): v for v in lists}
        teams = []
        for side in ("home", "away"):
            v = score.get(g[f"{side}_score"]) if g["home_score"] != g["away_score"] else None
            v = v or lists[0 if side == "home" else 1]
            teams.append({"name": g[f"{side}_team_name"], "logo": "https://www.lnbp.mx" + g[f"{side}_logo"] if (g.get(f"{side}_logo") or "").startswith("/") else g.get(f"{side}_logo"),
                          "score": g[f"{side}_score"], "players": [
                player(p["name"].title(), p.get("jersey") or p.get("number"), p["starter"], p["minutes"] or 0, pts=p["pts"], reb=p["reb"], oreb=p["reb_off"], ast=p["ast"],
                       stl=p["stl"], blk=p["blk"], tov=p["to"], pf=p["fouls"], fgm=p["fg_made"], fga=p["fg_attempted"],
                       tpm=p["three_made"], tpa=p["three_attempted"], ftm=p["ft_made"], fta=p["ft_attempted"]) for p in v]})
        return {"id": gid, "d": d, "comp": "Mexico LNBP", "teams": teams}
    return many("lnbp", list(by), fetch)


# ---------------------------------------------------------------- Genius LiveStats leagues
LIVE = "https://fibalivestats.dcd.shared.geniussports.com/data"
HOSTED = "https://hosted.dcd.shared.geniussports.com"


def genius_game(gid, day, comp):
    d = get(f"{LIVE}/{gid}/data.json").json()
    teams = []
    for k in ("1", "2"):
        t = d["tm"][k]
        shots = {}
        for s in t.get("shot") or []:
            x, y = float(s["x"]), float(s["y"])
            if x > 50:  # put every shot on one half
                x, y = 100 - x, 100 - y
            shots.setdefault(str(s["p"]), []).append([round(y / 2, 1), round((x * 0.28 - 1.575) * 3.281, 1), int(s.get("r") or 0)])
        ps = [player(f"{p.get('internationalFirstName') or p.get('firstName')} {p.get('internationalFamilyName') or p.get('familyName')}",
                     p.get("shirtNumber"), p.get("starter"), mins(p.get("sMinutes")), pts=p["sPoints"], reb=p["sReboundsTotal"],
                     oreb=p["sReboundsOffensive"], ast=p["sAssists"], stl=p["sSteals"], blk=p["sBlocks"], tov=p["sTurnovers"],
                     pf=p["sFoulsPersonal"], fgm=p["sFieldGoalsMade"], fga=p["sFieldGoalsAttempted"], tpm=p["sThreePointersMade"],
                     tpa=p["sThreePointersAttempted"], ftm=p["sFreeThrowsMade"], fta=p["sFreeThrowsAttempted"], shots=shots.get(pno),
                     photo=p.get("photoS")) for pno, p in t["pl"].items()]
        teams.append({"name": t["name"], "logo": (t.get("logoS") or {}).get("url") or t.get("logo"),
                      "score": n(t.get("full_score") or t.get("score")), "players": ps})
    return {"id": gid, "d": day, "comp": comp, "teams": teams}


def hosted(org, comps, start=START):
    """comps: {competition id: name}. The hosted schedule pages list every game with its status."""
    out = []
    for cid, comp in comps.items():
        page = get(f"{HOSTED}/{org}/en/competition/{cid}/schedule?roundNumber=-1").text
        days = {}
        for b in re.split(r'(?=<div class="match-wrap )', page)[1:]:
            m, w = re.search(r"extfix_(\d+)", b), re.search(r'match-time"><h6>[^<]*</h6><span>([^<]+)', b)
            if "STATUS_COMPLETE" in b[:80] and m and w:
                days[m[1]] = dt.datetime.strptime(",".join(w[1].split(",")[:2]), "%b %d, %Y").date().isoformat()
        days = {k: v for k, v in days.items() if v >= start}
        out += many(f"genius_{org}_{cid}", list(days), lambda g, days=days, comp=comp: genius_game(g, days[g], comp))
    return out


def romania():
    t = rsc(get("https://www.romania.basketball/campionat-masculin/liga-nationala-de-baschet-masculin").text)
    days = {}
    for m in re.finditer(r'"matches":(?=\[\{"id":\d)', t):
        for g in decode_at(t, m.end()):
            if g["state"] == "final" and g["home"]["score"]:
                days[str(g["id"])] = local_day(g["startsAt"], "Europe/Bucharest")
    return many("genius_FRB", list(days), lambda g: genius_game(g, days[g], "Romania LNBM"))


# ---------------------------------------------------------------- U SPORTS
USPORTS = "https://en.usports.ca"


def usports(start="2026-11-01"):
    """Regular-season games (preseason is skipped). The site asks for 10 seconds between pages, so one at a time."""
    page = get(f"{USPORTS}/sports/mbkb/2026-27/schedule").text
    logos = {htmlmod.unescape(nm): u for u, nm in re.findall(r'<img src="(https://cdn\.prestosports\.com/[^"]+)" alt="([^"]+) team logo"', page)}
    if logos:
        (ROOT / "data" / "usports_logos.json").write_text(json.dumps(logos, ensure_ascii=False, indent=0))
    ids = {}
    for gid, d in re.findall(r"/sports/mbkb/2026-27/boxscores/((\d{8})_\w+)\.xml", page):
        day = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        if start <= day < TODAY.isoformat():
            ids[gid] = day
    clean = lambda x: htmlmod.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x))).strip()

    stopped = []

    def fetch(gid):
        if stopped:
            return None
        time.sleep(10)
        r = get(f"{USPORTS}/sports/mbkb/2026-27/boxscores/{gid}.xml")
        if r.status_code != 200 or "just a moment" in r.text[:3000].lower():  # the site is turning us away: stop, try tomorrow
            stopped.append(gid)
            print(f"::warning::U SPORTS: the site declined a page (HTTP {r.status_code}); keeping the games saved so far")
            return None
        t = r.text
        tables = re.findall(r"<table.*?</table>", t, re.S)
        full = [x for x in tables if 'class="player-name"' in x and "FGM-A" in x][:2]  # the whole game comes before the quarters
        line = next((x for x in tables if "Final" in x[:600]), None)
        if len(full) < 2 or not line:
            return None  # not played, or no stats entered yet
        scores = [int(clean(re.findall(r"<t[dh].*?</t[dh]>", r, re.S)[-1])) for r in re.findall(r"<tr.*?</tr>", line, re.S)[-2:]]
        teams = []
        for tb, score in zip(full, scores):
            ps, starter = [], True
            for row in re.findall(r"<tr.*?</tr>", tb, re.S):
                if "group-head" in row:
                    starter = "STARTERS" in row
                m = re.search(r'/players/(\w+)"[^>]*class="player-name"[^>]*>(.*?)</a>', row, re.S)
                c = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
                if not m or len(c) < 13:
                    continue
                (fgm, fga), (tpm, tpa), (ftm, fta) = (x.split("-") for x in c[1:4])
                no = re.search(r'class="uniform">(.*?)<', row)
                ps.append(player(clean(m[2]), no[1] if no else "", starter, float(n(c[0])), pts=c[12], oreb=c[4], reb=c[6], ast=c[7], stl=c[8], blk=c[9],
                                 tov=c[10], pf=c[11], fgm=fgm, fga=fga, tpm=tpm, tpa=tpa, ftm=ftm, fta=fta, ref=m[1]))
            teams.append({"name": clean(re.search(r'class="team-name">(.*?)</span>', tb, re.S)[1]), "logo": None, "score": score, "players": ps})
        return {"id": gid, "d": ids[gid], "comp": "U SPORTS", "teams": teams[::-1]}  # visitors are listed first
    return many("usports", list(ids), fetch, workers=1)


# ---------------------------------------------------------------- Australia NBL
NBL = "https://schedule.nbl.com.au/api/calendar"


def nbl_schedule():
    ms = get(f"{NBL}/schedule?league=nbl&limit=500&offset=0").json()["matches"]
    return [m for m in ms if m["season_type"] == "regular"]


def nbl():
    by = {m["id"]: m for m in nbl_schedule() if m["phase"] == "complete" and m.get("home_score")}

    def fetch(gid):
        m = by[gid]
        mj = get(f"{NBL}/match?match={gid}&league=nbl").json()["match"]
        rows = mj["player_match_statistics"]
        rows = [r for r in rows if str(r["period"]) == "0" and r["participated"]]
        teams = []
        for side in ("home", "away"):
            ps = [player(r["player"]["full_name"], r.get("jersey_number"), r["starter"], mins(r["minutes"]), pts=r["points"], reb=r["rebounds"],
                         oreb=r["offensive_rebounds"], ast=r["assists"], stl=r["steals"], blk=r["blocks"], tov=r["turnovers"], pf=r["fouls"],
                         fgm=r["field_goals_made"], fga=r["field_goals_attempted"], tpm=r["three_points_made"], tpa=r["three_points_attempted"],
                         ftm=r["free_throws_made"], fta=r["free_throws_attempted"], photo=r["player"].get("image"))
                  for r in rows if r["team"]["external_id"] == mj[f"{side}_team"]["external_id"]]
            teams.append({"name": m[side]["name"], "logo": m[side]["logo"], "score": m[f"{side}_score"], "players": ps})
        day = dt.datetime.fromtimestamp(m["starts_at_ms"] / 1000, ZoneInfo("Australia/Sydney")).date().isoformat()
        return {"id": gid, "d": day, "comp": "Australia NBL", "teams": teams}
    return many("nbl", list(by), fetch)


LEAGUES = {
    "EuroLeague": lambda: euroleague("E", "EuroLeague"),
    "EuroCup": lambda: euroleague("U", "EuroCup"),
    "Spain ACB": acb,
    "Italy LBA": lba,
    "Germany BBL": bbl,
    "Poland PLK": plk,
    "ABA League": aba,
    "Mexico LNBP": lnbp,
    "UK SLB": lambda: hosted("SLB", {"49597": "UK SLB", "49599": "UK SLB Cup"}),
    "Sweden SBL": lambda: hosted("SBF", {"49088": "Sweden Basketligan", "48974": "Sweden SBL"}),
    "Iceland": lambda: hosted("KKI", {"49040": "Iceland Urvalsdeild"}),
    "Romania LNBM": romania,
    "Australia NBL": nbl,
    "CEBL": lambda: hosted("CEBL", {"47852": CEBL}, "2026-05-01"),
    "U SPORTS": usports,
}


def usports_file():
    """The copy update_usports.py pushed from a normal computer (GitHub's servers are refused by the U SPORTS site)."""
    import gzip
    f = ROOT / "data" / "usports_games.json.gz"
    return json.loads(gzip.decompress(f.read_bytes())) if f.exists() else {"asof": "", "games": [], "ahead": []}


STALE = {}  # leagues shown from an older pull because today's failed: {league: last game date}


def collect(only=None):
    """{league: [games]}; a league that fails is reported and skipped."""
    out = {}
    for name, fn in LEAGUES.items():
        if only and name not in only:
            continue
        t0 = time.time()
        try:
            out[name] = [g for g in fn() if (START if name != "CEBL" else "2026-05-01") <= g["d"] <= TODAY.isoformat()]
        except Exception as e:  # noqa: BLE001
            mine = usports_file() if name == "U SPORTS" else None
            if mine and mine["games"]:
                out[name] = mine["games"]
                print(f"  {name}: using the copy from {mine['asof']} ({len(out[name])} games)")
                if (TODAY - dt.date.fromisoformat(mine["asof"])).days > 3:
                    STALE[name] = mine["asof"]
                continue
            saved = CACHE / f"last_{name}.json"
            print(f"::warning::{name}: FAILED ({type(e).__name__}: {str(e)[:160]})" + (", using the last good pull" if saved.exists() else ""))
            if saved.exists():
                out[name] = json.loads(saved.read_text())
                STALE[name] = max((g["d"] for g in out[name]), default="")
            continue
        (CACHE / f"last_{name}.json").write_text(json.dumps(out[name], ensure_ascii=False))
        gs = out[name]
        bad = sum(abs(sum(p["pts"] for p in t["players"]) - (t["score"] or 0)) > 0 for g in gs for t in g["teams"])
        days = sorted(g["d"] for g in gs)
        print(f"  {name}: {len(gs)} games {days[0] if days else ''}..{days[-1] if days else ''}, "
              f"{bad} of {2 * len(gs)} team totals don't add up, {time.time() - t0:.0f}s")
    return out


if __name__ == "__main__":
    import sys
    collect(sys.argv[1:] or None)
