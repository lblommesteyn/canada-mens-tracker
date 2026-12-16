"""ESPN box scores read directly: the whole G League season, plus any recent NCAA / NBA games that
SportsDataverse's morning files don't have yet. Same columns as SportsDataverse, only those the site uses."""
import datetime as dt
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

API = "https://site.api.espn.com/apis/site/v2/sports/basketball"
SLUG = {"NCAA": "mens-college-basketball", "NBA": "nba", "G League": "nba-development"}
CACHE = Path(__file__).parent / "data" / "raw" / "gleague"
DAYS = 4  # look back this many days (yesterday and the 3 before it)


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _split(x):
    m, _, a = str(x).partition("-")
    return _num(m), _num(a)


def game_rows(league, event_id, game_date, season):
    s = requests.get(f"{API}/{SLUG[league]}/summary", params={"event": event_id}, timeout=30).json()
    comp = s["header"]["competitions"][0]
    season_type = int(s["header"].get("season", {}).get("type", 2))
    when = pd.Timestamp(comp["date"]).tz_convert("America/New_York")
    teams = {c["team"]["id"]: c for c in comp["competitors"]}
    box = []
    for side in s["boxscore"].get("players", []):
        t = side["team"]
        me = teams[t["id"]]
        opp = next(c for i, c in teams.items() if i != t["id"])
        ot = opp["team"]
        st = side["statistics"][0]
        for a in st["athletes"]:
            v = dict(zip(st["keys"], a.get("stats") or []))
            fgm, fga = _split(v.get("fieldGoalsMade-fieldGoalsAttempted"))
            tpm, tpa = _split(v.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
            ftm, fta = _split(v.get("freeThrowsMade-freeThrowsAttempted"))
            ath = a["athlete"]
            if "id" not in ath:  # ESPN lists a few G League call-ups without a profile
                continue
            box.append({
                "game_id": int(event_id), "season": season, "season_type": season_type,
                "game_date": game_date, "game_date_time": when,
                "athlete_id": float(ath["id"]), "athlete_display_name": ath.get("displayName"),
                "team_id": int(t["id"]), "team_name": t.get("name"), "team_location": t.get("location"),
                "team_short_display_name": t.get("shortDisplayName"),
                "minutes": _num(v.get("minutes")), "field_goals_made": fgm, "field_goals_attempted": fga,
                "three_point_field_goals_made": tpm, "three_point_field_goals_attempted": tpa,
                "free_throws_made": ftm, "free_throws_attempted": fta,
                "offensive_rebounds": _num(v.get("offensiveRebounds")),
                "defensive_rebounds": _num(v.get("defensiveRebounds")), "rebounds": _num(v.get("rebounds")),
                "assists": _num(v.get("assists")), "steals": _num(v.get("steals")), "blocks": _num(v.get("blocks")),
                "turnovers": _num(v.get("turnovers")), "fouls": _num(v.get("fouls")), "points": _num(v.get("points")),
                "starter": bool(a.get("starter")), "ejected": bool(a.get("ejected")),
                "did_not_play": bool(a.get("didNotPlay")) or not a.get("stats"),
                "athlete_jersey": ath.get("jersey"), "athlete_short_name": ath.get("shortName"),
                "athlete_headshot_href": (ath.get("headshot") or {}).get("href"),
                "athlete_position_name": (ath.get("position") or {}).get("name"),
                "athlete_position_abbreviation": (ath.get("position") or {}).get("abbreviation"),
                "team_display_name": t.get("displayName"), "team_uid": t.get("uid"), "team_slug": t.get("slug"),
                "team_logo": t.get("logo"), "team_abbreviation": t.get("abbreviation"),
                "team_color": t.get("color"), "team_alternate_color": t.get("alternateColor"),
                "home_away": me.get("homeAway"), "team_winner": bool(me.get("winner")),
                "team_score": int(me.get("score") or 0),
                "opponent_team_id": int(ot["id"]), "opponent_team_name": ot.get("name"),
                "opponent_team_location": ot.get("location"), "opponent_team_display_name": ot.get("displayName"),
                "opponent_team_abbreviation": ot.get("abbreviation"),
                "opponent_team_logo": (ot.get("logos") or [{}])[0].get("href") or ot.get("logo"),
                "opponent_team_color": ot.get("color"), "opponent_team_alternate_color": ot.get("alternateColor"),
                "opponent_team_score": int(opp.get("score") or 0),
            })
    abbrev = {i: (c["team"].get("location"), c["team"].get("name"), c["team"].get("abbreviation"))
              for i, c in teams.items()}
    shots = []
    for p in s.get("plays", []):
        if not p.get("shootingPlay"):
            continue
        tid = (p.get("team") or {}).get("id")
        ids = [x["athlete"]["id"] for x in p.get("participants", [])]
        c = p.get("coordinate") or {}
        loc, mascot, ab = abbrev.get(tid, (None, None, None))
        shots.append({
            "game_id": int(event_id), "season": season, "period_number": int(p["period"]["number"]),
            "clock_display_value": p["clock"]["displayValue"], "team_id": int(tid) if tid else 0,
            "athlete_id_1": float(ids[0]) if ids else None, "athlete_id_2": float(ids[1]) if len(ids) > 1 else None,
            "type_id": int(p["type"]["id"]), "type_text": p["type"]["text"],
            "scoring_play": bool(p.get("scoringPlay")), "score_value": int(p.get("scoreValue") or 0),
            "coordinate_x_raw": _num(c.get("x")), "coordinate_y_raw": _num(c.get("y")),
            "team_name": loc, "team_mascot": mascot, "team_abbrev": ab,
        })
    return box, shots


def backfill(league, box_path, shots_path, season):
    """Append finished games from the last few days that the files lack. Never raises."""
    try:
        box = pd.read_parquet(box_path)
        shots = pd.read_parquet(shots_path)
        have = set(box.game_id.astype(int))
        today = dt.datetime.now(ZoneInfo("America/Toronto")).date()
        new_box, new_shots, added = [], [], []
        for back in range(DAYS, 0, -1):
            day = today - dt.timedelta(days=back)
            sb = requests.get(f"{API}/{SLUG[league]}/scoreboard", timeout=30,
                              params={"dates": day.strftime("%Y%m%d"), "limit": 500, **({"groups": 50} if league == "NCAA" else {})}).json()
            for e in sb.get("events", []):
                if int(e["id"]) in have or not e["status"]["type"].get("completed"):
                    continue
                if int((e.get("season") or {}).get("year", season)) != season:
                    continue
                try:
                    b, sh = game_rows(league, e["id"], day, season)
                except Exception as err:  # noqa: BLE001 - one bad game shouldn't stop the rest
                    print(f"  ESPN backfill {league}: game {e['id']} failed ({type(err).__name__}: {err})")
                    continue
                new_box += b
                new_shots += sh
                added.append(day)
        if not new_box:
            print(f"ESPN backfill {league}: SportsDataverse has every finished game; nothing to add.")
            return
        nb = pd.DataFrame(new_box)
        ns = pd.DataFrame(new_shots)
        for col in box.columns:
            if col in nb:
                try:
                    nb[col] = nb[col].astype(box[col].dtype)
                except (TypeError, ValueError):
                    pass
        for col in shots.columns:
            if col in ns:
                try:
                    ns[col] = ns[col].astype(shots[col].dtype)
                except (TypeError, ValueError):
                    pass
        pd.concat([box, nb], ignore_index=True).to_parquet(box_path)
        pd.concat([shots, ns], ignore_index=True).to_parquet(shots_path)
        counts = pd.Series(added).value_counts().sort_index()
        print(f"ESPN backfill {league}: added games SportsDataverse didn't have yet: "
              + ", ".join(f"{d} ({n})" for d, n in counts.items()))
    except Exception as err:  # noqa: BLE001 - fall back to the SportsDataverse data as is
        print(f"::warning::ESPN backfill failed ({type(err).__name__}: {err}); using SportsDataverse data only")


def gleague(season, start="2026-11-01"):
    """(box, shots) frames for every finished G League game this season; each game is read once and cached."""
    today = dt.datetime.now(ZoneInfo("America/Toronto")).date()
    CACHE.mkdir(parents=True, exist_ok=True)
    day, todo = dt.date.fromisoformat(start), []
    while day <= today:
        f = CACHE / f"day_{day}.json"
        if f.exists():
            ids = json.loads(f.read_text())
        else:
            sb = requests.get(f"{API}/{SLUG['G League']}/scoreboard", params={"dates": day.strftime("%Y%m%d")}, timeout=30).json()
            ev = sb.get("events", [])
            ids = [e["id"] for e in ev if e["status"]["type"].get("completed")]
            if day < today - dt.timedelta(days=2):  # older days don't change
                f.write_text(json.dumps(ids))
        todo += [(i, day) for i in ids]
        day += dt.timedelta(days=1)

    def one(x):
        gid, d = x
        f = CACHE / f"{gid}.json"
        if not f.exists():
            try:
                b, s = game_rows("G League", gid, d, season)
            except Exception as err:  # noqa: BLE001
                print(f"  G League game {gid} failed ({type(err).__name__}: {err})")
                return [], []
            if not b:
                return [], []
            f.write_text(json.dumps([b, s], default=str))
            time.sleep(0.2)
        return json.loads(f.read_text())
    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(one, todo))
    box, shots = pd.DataFrame([r for b, _ in res for r in b]), pd.DataFrame([r for _, s in res for r in s])
    box["game_date"] = pd.to_datetime(box.game_date).dt.date
    box["game_date_time"] = pd.to_datetime(box.game_date_time, utc=True).dt.tz_convert("America/New_York")
    print(f"  G League: {box.game_id.nunique()} games, {box.game_date.min()}..{box.game_date.max()}")
    return box, shots
