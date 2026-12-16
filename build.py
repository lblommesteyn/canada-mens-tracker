"""Builds the Canadian men's basketball tracker: one self-contained page, docs/index.html.

  python build.py             download fresh data and build
  python build.py --offline   reuse the downloaded NCAA / NBA files (overseas games are still refreshed)
  python build.py --no-feeds  also skip the overseas leagues (layout work)

Adapted from Canada Basketball's SWNT Tracker (github.com/Canada-Basketball/SWNT_Tracker): same page, men's data,
open sources only. No paid login is needed."""
import base64, hashlib, io, json, re, sys, time, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from PIL import Image

import enrich
import espn
import feeds
import players as plist
import prep
import canada
import strength
import upcoming

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "docs" / "index.html"
REL = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download"
TODAY = dt.datetime.now(ZoneInfo("America/Toronto")).date()
SEASON = 2027  # ESPN labels a season by its end year
SOURCES = [("NCAA", 2026), ("NCAA", 2027), ("NBA", 2026), ("NBA", 2027)]
HOOP_Y = 1.0
PHOTO_W, LOGO_W = 300, 120


def season_label(season):
    return f"{season - 1}-{str(season)[2:]}"


def fetch(offline):
    RAW.mkdir(parents=True, exist_ok=True)
    for league, season in SOURCES:
        for kind, name in (("player_boxscores", "player_box"), ("shots", "shots")):
            dest = RAW / f"{league.lower()}_{name}_{season}.parquet"
            if dest.exists() and (offline or season < SEASON):  # last season is final
                continue
            r = requests.get(f"{REL}/{plist.TAGS[league]}_{kind}/{name}_{season}.parquet", timeout=180)
            r.raise_for_status()
            dest.write_bytes(r.content)
    if not offline:  # games missing from this morning's files come straight from ESPN
        for lg in ("NCAA", "NBA"):
            espn.backfill(lg, RAW / f"{lg.lower()}_player_box_{SEASON}.parquet", RAW / f"{lg.lower()}_shots_{SEASON}.parquet", SEASON)


def load(gl):
    box, shots = [], []
    for league, season in SOURCES:
        box.append(pd.read_parquet(RAW / f"{league.lower()}_player_box_{season}.parquet").assign(league=league, skey=f"{league}-{season}"))
        shots.append(pd.read_parquet(RAW / f"{league.lower()}_shots_{season}.parquet").assign(skey=f"{league}-{season}"))
    box.append(gl[0].assign(league="G League", skey=f"GLeague-{SEASON}"))
    shots.append(gl[1].assign(skey=f"GLeague-{SEASON}"))
    box, shots = pd.concat(box, ignore_index=True), pd.concat(shots, ignore_index=True)
    box = box[~((box.league == "NBA") & box.season_type.eq(1))]  # no preseason
    box["game_date"] = pd.to_datetime(box.game_date).dt.date
    sat = box.did_not_play.astype("boolean").fillna(False).astype(bool)
    global DNP
    DNP = box[sat]
    box = box[~sat & box.minutes.fillna(0).gt(0)]
    shots = shots[~shots.type_text.str.contains("Free", na=False) & shots.coordinate_x_raw.between(0, 50) & shots.coordinate_y_raw.between(-6, 40)]
    return box, shots


_img_cache = {}


def data_uri(url, width):
    """Download an image once, shrink it, save it as docs/img/<hash>.webp and return that path (None if unavailable)."""
    if not url or not isinstance(url, str):
        return None
    name = hashlib.sha1(f"{url}|{width}".encode()).hexdigest()[:16] + ".webp"
    if name in _img_cache:
        return _img_cache[name]
    dest, miss = OUT.parent / "img" / name, RAW / "img_missing" / name
    out = f"img/{name}"
    if not dest.exists():
        out = None
        if not (miss.exists() and time.time() - miss.stat().st_mtime < 7 * 86400):
            r = None
            for wait in (0, 3, 15):
                time.sleep(wait)
                try:
                    r = requests.get(url, headers=feeds.UA, timeout=30)
                    break
                except requests.RequestException:  # connection trouble, not a missing photo: try again, and again on the next build
                    continue
            try:
                im = Image.open(io.BytesIO(r.content)).convert("RGBA") if r is not None else None
            except Exception:  # noqa: BLE001 - not an image: initials are shown; tried again in a week
                im = None
                miss.parent.mkdir(parents=True, exist_ok=True)
                miss.touch()
            if im:
                im.thumbnail((width, width * 2))
                dest.parent.mkdir(parents=True, exist_ok=True)
                im.save(dest, "WEBP", quality=84)
                out = f"img/{name}"
    _img_cache[name] = out
    return out


def r1(x):
    return None if pd.isna(x) else round(float(x), 1)


def season_summary(g):
    n = len(g)
    s = g[["minutes", "points", "rebounds", "offensive_rebounds", "assists", "steals", "blocks",
           "turnovers", "fouls", "field_goals_made", "field_goals_attempted",
           "three_point_field_goals_made", "three_point_field_goals_attempted",
           "free_throws_made", "free_throws_attempted"]].sum()
    pct = lambda m, a: None if a == 0 else round(100 * m / a, 1)
    tsa = s.field_goals_attempted + 0.44 * s.free_throws_attempted
    return {
        "gp": n, "gs": int(g.starter.fillna(False).sum()),
        "mpg": r1(s.minutes / n), "ppg": r1(s.points / n), "rpg": r1(s.rebounds / n),
        "apg": r1(s.assists / n), "spg": r1(s.steals / n), "bpg": r1(s.blocks / n),
        "tpg": r1(s.turnovers / n),
        "fg": pct(s.field_goals_made, s.field_goals_attempted),
        "tp": pct(s.three_point_field_goals_made, s.three_point_field_goals_attempted),
        "tpa": r1(s.three_point_field_goals_attempted / n),
        "ft": pct(s.free_throws_made, s.free_throws_attempted),
        "ts": None if tsa == 0 else round(100 * s.points / (2 * tsa), 1),
    }


CONF_FILE = ROOT / "data" / "ncaa_conferences.json"  # {ESPN team id: conference}, refreshed each build
CONF_SHORT = {"Atlantic Coast Conference": "ACC", "Southeastern Conference": "SEC", "Big Ten Conference": "Big Ten",
              "Big 12 Conference": "Big 12", "Big East Conference": "Big East", "Pac-12 Conference": "Pac-12",
              "Atlantic 10 Conference": "Atlantic 10", "Mountain West Conference": "Mountain West",
              "Mid-American Conference": "MAC", "Missouri Valley Conference": "Missouri Valley",
              "Mid-Eastern Athletic Conference": "MEAC", "Coastal Athletic Association": "CAA"}


def conferences():
    """D-I team id -> conference, from ESPN's conference list. ESPN lists only 25 conferences (all of the
    Power conferences in full); other teams have no conference here and count as "other conferences".
    If ESPN is unavailable, the last saved list is used."""
    try:
        r = requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/groups",
                         timeout=30)
        r.raise_for_status()
        out = {}
        for g in r.json()["groups"]:
            for c in g.get("children", []):
                name = CONF_SHORT.get(c["name"], c["name"].removesuffix(" Conference"))
                for t in c.get("teams", []):
                    out[str(t["id"])] = name
        if len(out) > 100:
            CONF_FILE.write_text(json.dumps(out, indent=0, sort_keys=True))
            return out
    except Exception as e:  # noqa: BLE001
        print("  conferences: ESPN unavailable, using the saved list:", e)
    return json.loads(CONF_FILE.read_text()) if CONF_FILE.exists() else {}


CONFS = None


def build_player(p, box, shots, data_date, logos):
    base = {"name": p["name"], "note": p.get("note", ""), "manual_team": p.get("team", ""),
            **{k: p[k] for k in ("level", "hometown", "ht", "ht_src", "wt", "wt_src", "dob", "cls", "elig", "combine", "career") if p.get(k)}}  
    if not p.get("espn_id"):
        return {**base, "covered": False}
    g = box[box.athlete_id == p["espn_id"]].sort_values("game_date_time")
    if g.empty:
        return {**base, "covered": False}
    last = g.iloc[-1]
    seasons = []
    for skey, sg in g.groupby("skey", sort=False):
        lg = sg.iloc[-1]
        seasons.append({
            "key": skey, "league": lg.league, "label": season_label(int(lg.season)),
            "team": lg.team_location, "team_full": lg.team_display_name,
            "logo": (lambda u: logos.setdefault(u, u) if u else None)(
                lg.team_logo if isinstance(lg.team_logo, str) else None),
            "last": str(lg.game_date), **season_summary(sg),
        })
        if lg.league == "NCAA":
            global CONFS
            if CONFS is None:
                CONFS = conferences()
            seasons[-1]["conf"] = CONFS.get(str(int(lg.team_id)), "")
    seasons.sort(key=lambda s: s["last"], reverse=True)
    games = []
    for _, r in g.iloc[::-1].iterrows():
        games.append({
            "d": str(r.game_date), "s": r.skey, "po": int(r.season_type) == 3,
            "opp": r.opponent_team_location, "oppab": r.opponent_team_abbreviation,
            "ha": "vs" if r.home_away == "home" else "@",
            "wl": "W" if r.team_winner else "L", "sc": f"{int(r.team_score)}-{int(r.opponent_team_score)}",
            "st": bool(r.starter), "min": int(r.minutes), "pts": int(r.points), "reb": int(r.rebounds),
            "oreb": int(r.offensive_rebounds), "ast": int(r.assists), "stl": int(r.steals),
            "blk": int(r.blocks), "tov": int(r.turnovers), "pf": int(r.fouls),
            "fgm": int(r.field_goals_made), "fga": int(r.field_goals_attempted),
            "tpm": int(r.three_point_field_goals_made), "tpa": int(r.three_point_field_goals_attempted),
            "ftm": int(r.free_throws_made), "fta": int(r.free_throws_attempted),
        })
    dnp = [{"d": str(r.game_date), "s": r.skey, "opp": r.opponent_team_location, "oppab": r.opponent_team_abbreviation,
            "ha": "vs" if r.home_away == "home" else "@", "wl": "W" if r.team_winner else "L",
            "sc": f"{int(r.team_score)}-{int(r.opponent_team_score)}", "team": r.team_location}
           for r in DNP[(DNP.athlete_id == p["espn_id"]) & DNP.skey.isin(g.skey.unique())]
           .sort_values("game_date", ascending=False).itertuples()]
    sh = shots[shots.athlete_id_1 == p["espn_id"]]
    shot_map = {k: [[round(float(x), 1), round(float(y) - HOOP_Y, 1), int(m)]
                    for x, y, m in zip(v.coordinate_x_raw, v.coordinate_y_raw, v.scoring_play)]
                for k, v in sh.groupby("skey")}
    days_since = (TODAY - last.game_date).days
    return {
        **base, "covered": True, "espn_id": int(p["espn_id"]),
        "jersey": str(last.athlete_jersey or ""), "pos": last.athlete_position_abbreviation or "",
        "photo": data_uri(last.athlete_headshot_href if isinstance(last.athlete_headshot_href, str) else p.get("photo_url"), PHOTO_W),
        "team": last.team_location, "team_full": last.team_display_name,
        "team_color": "#" + (last.team_color if isinstance(last.team_color, str) else "666666"), "league": last.league,
        "last_game": str(last.game_date), "last_espn": str(last.game_date), "days_since": days_since,
        "seasons": seasons, "games": games, "shots": shot_map, "dnp": dnp,
    }


def summarize_games(gs):
    n = len(gs)
    tot = {k: sum(g[k] for g in gs) for k in ("min", "pts", "reb", "ast", "stl", "blk", "tov",
                                              "fgm", "fga", "tpm", "tpa", "ftm", "fta")}
    pct = lambda m, a: None if a == 0 else round(100 * m / a, 1)
    tsa = tot["fga"] + 0.44 * tot["fta"]
    return {
        "gp": n, "gs": sum(1 for g in gs if g["st"]), "gs_known": all(g["st"] is not None for g in gs),
        "mpg": r1(tot["min"] / n), "ppg": r1(tot["pts"] / n), "rpg": r1(tot["reb"] / n),
        "apg": r1(tot["ast"] / n), "spg": r1(tot["stl"] / n), "bpg": r1(tot["blk"] / n),
        "tpg": r1(tot["tov"] / n), "fg": pct(tot["fgm"], tot["fga"]), "tp": pct(tot["tpm"], tot["tpa"]),
        "tpa": r1(tot["tpa"] / n), "ft": pct(tot["ftm"], tot["fta"]),
        "ts": None if tsa == 0 else round(100 * tot["pts"] / (2 * tsa), 1),
    }


LOGOS = {}


def merge_overseas(pl, games, shots):
    """Club games: one season per competition, plus an all-competitions total when there is more than one."""
    by = {}
    for g in games:
        by.setdefault(g["s"], []).append(g)
    logo = lambda gs: next((g["logo"] for g in gs if g.get("logo") and (g["team"] == gs[0]["team"] or plist.club_words(g["team"]) & plist.club_words(gs[0]["team"]))), None)
    seasons = [{"key": k, "league": k.split("|")[0], "label": k.split("|")[1], "team": gs[0]["team"], "short": gs[0]["team"], "team_full": gs[0]["team"],
                "logo": logo(gs) or logo(games), "last": gs[0]["d"], **summarize_games(gs)} for k, gs in by.items()]
    by = {k: gs for k, gs in by.items() if not k.startswith("CEBL|")}  # last summer is not part of this season's total
    if len(by) > 1:
        year = [g for g in games if not g["s"].startswith("CEBL|")]
        comps = sorted(by, key=lambda k: -len(by[k]))
        seasons.append({"key": "All club|" + feeds.SEASON, "league": " + ".join(k.split("|")[0] for k in comps), "label": feeds.SEASON, "team": games[0]["team"],
                        "short": games[0]["team"], "team_full": games[0]["team"], "logo": logo(games), "last": games[0]["d"], "parts": list(by), **summarize_games(year)})
        shots = {**shots, "All club|" + feeds.SEASON: [x for k, v in shots.items() if k in by for x in v]}
    seasons.sort(key=lambda s: (s["last"], s["key"].startswith("All club")), reverse=True)
    for s in seasons:
        if s["logo"]:
            LOGOS[s["logo"]] = s["logo"]
    keep = [{k: v for k, v in g.items() if k not in ("logo", "no", "ph")} for g in games]
    newer = games[0]["d"] >= pl.get("last_game", "")
    pl.update(covered=True, seasons=sorted(seasons + pl.get("seasons", []), key=lambda s: (s["last"], s["key"].startswith("All club")), reverse=True),
              games=sorted(keep + pl.get("games", []), key=lambda g: g["d"], reverse=True), shots={**pl.get("shots", {}), **shots},
              last_game=max(games[0]["d"], pl.get("last_game", "")), sources=sorted(set(pl.get("sources", [])) | {"League box scores"}))
    pl["days_since"] = (TODAY - dt.date.fromisoformat(pl["last_game"])).days
    if newer:
        pl.update(team=games[0]["team"], team_full=games[0]["team"], league=games[0]["s"].split("|")[0])
        pl["jersey"] = next((g["no"] for g in games if g.get("no")), "") or pl.get("jersey", "")


def club_games(feed_games, pool):
    """{player key: ([games], {competition: shots})} for everyone on the list."""
    want, out = {plist.key(p["name"]) for p in pool if not p.get("us")}, {}
    us = {p["us"]: p for p in pool if p.get("us")}
    us_logos = plist.load_json("usports_logos.json", {})
    us_cebl = {plist.key(p["name"]): p["us"] for p in us.values() if p.get("cebl")}
    for gs in feed_games.values():
        for g in gs:
            for i, t in enumerate(g["teams"]):
                for p in t["players"]:
                    k = plist.key(p["name"])
                    if g["comp"] == "U SPORTS":
                        k = p["ref"] if p.get("ref") in us else None
                    elif g["comp"] == feeds.CEBL and k in us_cebl:
                        k = us_cebl[k]
                    elif k not in want:
                        k = None
                    if not k or p["min"] <= 0:
                        continue
                    o = g["teams"][1 - i]
                    sk = feeds.season_key(g["comp"])
                    games, shots = out.setdefault(k, ([], {}))
                    games.append({"d": g["d"], "s": sk, "team": t["name"], "po": False, "opp": o["name"], "oppab": o["name"], "ha": "vs" if i == 0 else "@",
                                  "wl": "W" if t["score"] > o["score"] else "L", "sc": f"{t['score']}-{o['score']}", "st": p["st"], "logo": t["logo"] or us_logos.get(t["name"]) if g["comp"] == "U SPORTS" else t["logo"],
                                  "no": p["no"], **{x: p[x] for x in ("min", "pts", "reb", "oreb", "ast", "stl", "blk", "tov", "pf", "fgm", "fga", "tpm", "tpa", "ftm", "fta")}})
                    if p.get("shots"):
                        shots.setdefault(sk, []).extend(x for x in p["shots"] if x[1] <= 40)
    for games, _ in out.values():
        games.sort(key=lambda g: g["d"], reverse=True)
    return out


def season_totals(box, feed_games):
    """One line per player per league season, for EVERYONE in the league, as the base for percentiles."""
    b = box.assign(id=box.athlete_id.astype(int).map(lambda i: f"e{i}"))
    cols = {"minutes": "min", "points": "pts", "rebounds": "reb", "offensive_rebounds": "oreb", "assists": "ast", "steals": "stl", "blocks": "blk", "turnovers": "tov", "fouls": "pf",
            "field_goals_made": "fgm", "free_throws_made": "ftm",
            "field_goals_attempted": "fga", "three_point_field_goals_made": "tpm", "three_point_field_goals_attempted": "tpa", "free_throws_attempted": "fta"}
    t = b.groupby(["id", "skey"])[list(cols)].sum().rename(columns=cols).astype(float)
    t["gp"] = b.groupby(["id", "skey"]).size()
    rows = [{"id": p.get("ref") if g["comp"] == "U SPORTS" else plist.key(p["name"]), "skey": feeds.season_key(g["comp"]), "gp": 1, **{c: p[c] for c in cols.values()}}
            for gs in feed_games.values() for g in gs for tm in g["teams"] for p in tm["players"] if p["min"] > 0]
    out = [t.reset_index()]
    if rows:
        out.append(pd.DataFrame(rows).groupby(["id", "skey"], as_index=False).sum())
    return pd.concat(out, ignore_index=True)


def rate_players(out, totals):
    """Adds to each player, from the leagues in his current season and last season:
    adj = [game score per 75 possessions on the NBA's scale, half the width of its 80% range]
    rt  = rating: league-adjusted minutes and production, weighted by how well they predict next season's minutes (strength.py).
    Leagues linked by fewer than 9 players are not rated."""
    S = json.loads((ROOT / "data" / "league_strength.json").read_text())
    past = json.loads((ROOT / "data" / "last_season.json").read_text())
    pace, t = strength.pace(totals, "skey"), totals.assign(gs=strength.gmsc(totals)).set_index(["id", "skey"])

    def line(lg, mins, gp, gs):
        L = S["leagues"].get(lg)
        if not L or L["movers"] < 9 or not mins or not gp:
            return None
        return {"min": mins, "R": strength.worth(gs, L, S), "R0": strength.worth(L["mean"], L, S), "M": mins / gp + L["m"], "v": ((L["hi"] - L["lo"]) / 2.56) ** 2}

    for pl, keys, eid, nm in out:
        if not pl.get("covered"):
            continue
        s0, cur = pl["seasons"][0], []
        for s in [s0] + [q for q in pl["seasons"][1:] if q["key"] in (s0.get("parts") or [])]:
            lg = LEAGUE_OF.get(s["key"]) or s["key"].split("|")[0]
            if lg == "NCAA":
                lg = strength.tier(s.get("conf", ""), s["team"])
            i = next((i for i in keys if (i, s["key"]) in t.index), None)
            if i is not None:
                r = t.loc[(i, s["key"])]
                cur.append(line(lg, float(r["min"]), float(r.gp), strength.POSS * r.gs / (r["min"] * pace[s["key"]])))
        cur = pd.DataFrame([x for x in cur if x])
        if not len(cur) or cur["min"].sum() < 60:
            continue
        before = [x for k in (f"NBA{eid}", f"NCAA{eid}", nm) for x in past.get(k, []) if not (s0["league"] == "CEBL" and x[1] > 2026)]
        old = pd.DataFrame([x for x in (line(lg, m, gp, gs) for lg, _, m, gp, gs in before) if x])
        w = cur["min"].sum()
        pl["adj"] = [round(float(((cur["min"] * cur.R).sum() + S["K"] * (cur["min"] * cur.R0).sum() / w) / (w + S["K"])), 1),
                     round(float(1.28 * (S["var"][0] + S["var"][1] / w + (cur["min"] * cur.v).sum() / w) ** .5), 1)]
        R, M = strength.blend(cur, old)
        pl["rt"] = round(max(0., float(S["role"][0] + S["role"][1] * R + S["role"][2] * M)), 1)
    for L in S["leagues"].values():  # what a 15 there is worth
        L["w"] = [round(strength.worth(15, {**L, "d": L[k]}, S), 1) for k in ("d", "lo", "hi")]
    nba = enrich.regulars(totals[totals.skey == f"NBA-{SEASON}"])
    avg = S["role"][0] + S["role"][1] * S["leagues"]["NBA"]["mean"] + S["role"][2] * float((nba["min"] / nba.gp).mean())
    return {"avg": round(avg, 1), "leagues": S["leagues"], "test": S["test"], "made": S["made"], "sd": S["role_sd"], "growth": S["growth"]}


def team_games(box, feed_games):
    """{(season key, team): sorted game dates}, to see how many of his team's games a player has missed."""
    out = {}
    for r in box[["skey", "team_location", "game_date", "game_id"]].drop_duplicates(["game_id", "team_location"]).itertuples():
        out.setdefault((r.skey, r.team_location), []).append(str(r.game_date))
    for gs in feed_games.values():
        for g in gs:
            for t in g["teams"]:
                out.setdefault((feeds.season_key(g["comp"]), t["name"]), []).append(g["d"])
    return {k: sorted(v) for k, v in out.items()}


LEAGUE_OF = {f"NCAA-{SEASON}": "NCAA", f"NBA-{SEASON}": "NBA", f"GLeague-{SEASON}": "G League"}


def add_context(pl, pid, pct, teams, sched):
    """Percentiles on each season, games missed since his last one, next games."""
    nxt = []
    for s in pl.get("seasons", []):
        for i in pid:
            if (i, s["key"]) in pct:
                s["pct"] = pct[(i, s["key"])]
        lg = LEAGUE_OF.get(s["key"]) or (s["key"].split("|")[0] if s["key"].endswith("|" + feeds.SEASON) else None)
        if not lg or s.get("parts") or (TODAY - dt.date.fromisoformat(s["last"])).days > 60:
            continue
        s["missed"] = sum(d > s["last"] for d in teams.get((s["key"], s["team"]), []))
        for g in sched.get((lg, plist.key(s["team_full"] if lg in LEAGUE_OF.values() else s["team"])), []):
            nxt.append(g)
    seen = set()
    pl["next"] = [g for g in sorted(nxt, key=lambda g: g[0]) if not (g[0] in seen or seen.add(g[0]))][:4]


def main():
    offline = "--offline" in sys.argv or "--no-feeds" in sys.argv
    print("NCAA / NBA / G League...")
    fetch(offline)
    gl = espn.gleague(SEASON)
    box, shots = load(gl)
    print("overseas leagues...")
    feed_games = {} if "--no-feeds" in sys.argv else feeds.collect()
    global CONFS
    CONFS = conferences()
    # D-I = a full schedule against D-I teams last season, or listed in a D-I conference now
    last = box[box.skey == f"NCAA-{SEASON - 1}"].groupby("team_id").game_id.nunique()
    d1 = set(last[last >= 20].index.astype(int)) | {int(i) for i in CONFS}
    pool = plist.build(SEASON, gl[0], feed_games, d1)
    rost = {(lg, y): plist.rosters(lg, y) for lg in plist.TAGS for y in (SEASON, SEASON - 1, SEASON - 2)}
    enrich.run(pool, SEASON, rost)
    totals = season_totals(box, feed_games)
    pct = enrich.league_percentiles(totals)
    teams = team_games(box, feed_games)
    print("schedules...")
    games_ahead, sched = upcoming.collect(), {}
    for g in games_ahead:
        for me, op, ha in ((g["home"], g["away"], "vs"), (g["away"], g["home"], "@")):
            sched.setdefault((g["lg"], plist.key(me)), []).append([g["t"], g["lg"], me, op, ha])
    club = club_games(feed_games, pool)
    data_date, logos, out, rated = box.game_date.max(), {}, [], []
    for p in pool:
        pl = build_player(p, box, shots, data_date, logos)
        if pl["covered"]:
            pl["sources"] = ["ESPN"]
        elif p["level"] == "NCAA":
            tid = box.loc[box.team_display_name == p["team"], "team_id"]
            pl["conf"] = CONFS.get(str(int(tid.iloc[0])), "") if len(tid) else ""
        k = p.get("us") or plist.key(p["name"])
        if p.get("us"):
            pl["id"] = hashlib.sha1(p["us"].encode()).hexdigest()[:6]
        if k in club:
            merge_overseas(pl, *club[k])
        for f in ("jersey", "pos"):
            pl[f] = pl.get(f) or p.get(f, "")
        pl["photo"] = pl.get("photo") or data_uri(p.get("photo_url"), PHOTO_W) or data_uri(p.get("photo_alt"), PHOTO_W)
        add_context(pl, [f"e{p['espn_id']}"] if p.get("espn_id") else [], pct, teams, sched)
        for s in pl.get("seasons", []):
            if "pct" not in s and (k, s["key"]) in pct:
                s["pct"] = pct[(k, s["key"])]
        pl["pos"] = p.get("pos") or pl["pos"][:1]
        rated.append((pl, ([f"e{p['espn_id']}"] if p.get("espn_id") else []) + [k], p.get("espn_id"), plist.key(p["name"])))
        out.append(pl)
    logos.update(LOGOS)
    uris = {u: data_uri(u, LOGO_W) for u in logos}
    for pl in out:
        for s in pl.get("seasons", []):
            s["logo"] = uris.get(s["logo"]) if s["logo"] else None
    cur = {"NCAA": f"NCAA-{SEASON}", "NBA": f"NBA-{SEASON}", "G League": f"GLeague-{SEASON}"}
    in_season = {lg: bool((TODAY - box[box.league == lg].game_date.max()).days <= 10) for lg in cur}
    leagues = {lg: {"games": len(gs), "last": max((g["d"] for g in gs), default="")} for lg, gs in feed_games.items()}
    newest = max([str(data_date)] + [x["last"] for x in leagues.values()])
    where = {}
    for i, p in enumerate(pool):
        where.setdefault(plist.key(p["name"]), []).append(i)
    groups = {}
    for g, v in plist.load_json("groups.json", {}).items():
        ids = [min(where[plist.key(nm)], key=lambda i: bool(pool[i].get("us")) and g == "Senior pool") for nm in v["players"] if plist.key(nm) in where]
        groups[g] = {"note": v["note"], "ids": ids, "link": v.get("link", ""),
                     "tags": [{**{k: t[k] for k in ("tag", "short", "what", "link")}, "ids": [i for i in ids if plist.key(pool[i]["name"]) in {plist.key(n) for n in t["players"]}]} for t in v.get("tags", [])],
                     "missing": [nm for nm in v["players"] if plist.key(nm) not in where and nm not in v.get("prospects", {})],
                     "prospects": [{"name": nm, **x} for nm, x in v.get("prospects", {}).items() if plist.key(nm) not in where]}
    levels = rate_players(rated, totals)
    print("  ratings:", sum("rt" in p for p in out))
    print("prep teams...")
    payload = {"prep": prep.collect(), "built": TODAY.isoformat(), "data_through": newest, "site": "canadians", "current": cur, "in_season": in_season,
               "club_season": feeds.SEASON, "leagues": leagues, "groups": groups, "metrics": [[k, lab] for k, lab, _ in enrich.METRICS], "ranges": enrich.league_ranges(totals), "strength": levels, "canada": canada.collect(),
               "stale": feeds.STALE, "players": out}
    svg = base64.b64encode((ROOT / "data" / "brand" / "cb-logo.svg").read_bytes()).decode()
    html = (ROOT / "template.html").read_text().replace("/*__DATA__*/null", json.dumps(payload, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")).replace(
        "/*__CB_LOGO__*/", "data:image/svg+xml;base64," + svg)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(html)
    missing = [lg for lg in feeds.LEAGUES if lg not in feed_games]
    if missing and feed_games:
        print("::warning::leagues missing from this build:", ", ".join(missing))
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB), {sum(p['covered'] for p in out)} of {len(out)} players with games, data through {newest}")


if __name__ == "__main__":
    main()
