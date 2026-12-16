"""How hard each league is to produce in, from players who played in more than one. One-off job: python strength.py
Writes data/league_strength.json. build.py uses it to put every player's game score on the NBA's scale.

Measure: game score per 75 possessions, so fast and slow leagues compare. For each player in two leagues in the same or back-to-back
seasons: change = strength of the old league - strength of the new one + growth. Weighted least squares over every move since 2018-19.
The season BEFORE a move is pulled toward the league average (K minutes of it): players move up after lucky years and down after bad ones.
The past seasons come from data/raw/strength (pull() fetches them once)."""
import glob
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import feeds
import players as P
from players import key

ROOT = Path(__file__).parent
RAW, OUT = ROOT / "data" / "raw" / "strength", ROOT / "data" / "league_strength.json"
K, POSS = 300, 75
HIGH = {"ACC", "Big Ten", "Big 12", "SEC", "Big East"}
MID = {"Atlantic 10", "American", "Mountain West", "Missouri Valley", "Pac-12", "West Coast"}
WCC = {"San Diego", "Loyola Marymount", "Pacific", "Pepperdine", "Portland", "San Francisco", "Santa Clara", "Saint Mary's", "Seattle U"}  # ESPN's list leaves this conference out
COLLEGE = {"NCAA high", "NCAA mid", "NCAA low", "U SPORTS"}
C = ["min", "pts", "fgm", "fga", "ftm", "fta", "oreb", "reb", "ast", "stl", "blk", "tov", "pf"]
BOX = {"minutes": "min", "points": "pts", "field_goals_made": "fgm", "field_goals_attempted": "fga", "free_throws_made": "ftm", "free_throws_attempted": "fta",
       "offensive_rebounds": "oreb", "rebounds": "reb", "assists": "ast", "steals": "stl", "blocks": "blk", "turnovers": "tov", "fouls": "pf"}
CEBL = {"23173": 2019, "26768": 2020, "29423": 2021, "33076": 2022, "35363": 2023, "37308": 2024, "40250": 2025}


def tier(conf, team=""):
    """NCAA level of a conference: power conferences and the Big East, mid-majors, everyone else."""
    return "NCAA high" if conf in HIGH else "NCAA mid" if conf in MID or team in WCC else "NCAA low"


def gmsc(t):
    return t.pts + .4 * t.fgm - .7 * t.fga - .4 * (t.fta - t.ftm) + .7 * t.oreb + .3 * (t.reb - t.oreb) + t.stl + .7 * t.ast + .7 * t.blk - .4 * t.pf - t.tov


def pace(t, by):
    """Possessions per team per minute in each league."""
    s = t.groupby(by)[["fga", "fta", "oreb", "tov", "min"]].sum()
    return (5 * (s.fga + .44 * s.fta - s.oreb + s.tov) / s["min"]).rename("pace")


def pull(last=2026):
    RAW.mkdir(parents=True, exist_ok=True)
    for lg, tag in P.TAGS.items():
        for y in range(2019, last):
            f = RAW / f"{lg}_{y}.parquet"
            if not f.exists():
                r = requests.get(f"{P.REL}/{tag}_player_boxscores/player_box_{y}.parquet", timeout=300)
                r.raise_for_status()
                f.write_bytes(r.content)
    for c in "EU":
        for y in range(2018, last):
            f = RAW / f"{c}{y}.json"
            if not f.exists():
                time.sleep(4)
                f.write_text(feeds.get(f"{feeds.EL.replace('/v2/', '/v3/')}/{c}/statistics/players/traditional",
                                       params={"seasonMode": "Single", "seasonCode": f"{c}{y}", "limit": 1000, "statisticMode": "Accumulated"}).text)
    for y in range(2018, last):
        for st in ("Showcase", "Regular Season"):
            f = RAW / f"G{y}_{st[0]}.json"
            if not f.exists():
                time.sleep(3)
                p = dict.fromkeys("College Conference Country DateFrom DateTo Division DraftPick DraftYear GameScope GameSegment Height Location Outcome PlayerExperience PlayerPosition SeasonSegment ShotClockRange StarterBench VsConference VsDivision Weight".split(), "")
                p |= {"LeagueID": "20", "MeasureType": "Base", "PerMode": "Totals", "PaceAdjust": "N", "PlusMinus": "N", "Rank": "N", "Season": f"{y}-{str(y + 1)[2:]}", "SeasonType": st,
                      **dict.fromkeys("LastNGames Month OpponentTeamID PORound Period TeamID".split(), 0)}
                r = requests.get("https://stats.gleague.nba.com/stats/leaguedashplayerstats", params=p, headers=feeds.UA | {"Referer": "https://stats.gleague.nba.com/"}, timeout=60)
                f.write_text(json.dumps(r.json()["resultSets"][0]))


def lines():
    """One row per player per league per season. y is the year the season ends; CEBL summers are y.5."""
    conf = json.loads((ROOT / "data" / "ncaa_conferences.json").read_text())
    b = pd.read_parquet(ROOT / "data/raw/ncaa_player_box_2026.parquet")
    n = b.groupby(["team_id", "team_location"]).game_id.nunique().reset_index()
    lv = {int(t): tier(c) for t, c in conf.items()} | {int(r.team_id): tier("", r.team_location) for r in n[n.game_id >= 20].itertuples() if str(int(r.team_id)) not in conf}
    rows = []

    def boxes(b, lg, y, who):
        b = b.rename(columns=BOX)
        for c in C:
            b[c] = pd.to_numeric(b[c], errors="coerce").fillna(0)
        b = b[b["min"] > 0].assign(lg=lg if isinstance(lg, str) else b.team_id.map(lv), y=float(y), name=b.athlete_display_name.fillna("").map(key), src=who)
        b = b[b.lg.notna()]
        rows.append(b.assign(id=who + b.athlete_id.astype(int).astype(str))[C + ["id", "name", "src", "lg", "y"]])

    for lg in ("NBA", "NCAA"):
        for y in range(2019, 2028):
            f = RAW / f"{lg}_{y}.parquet"
            b = pd.read_parquet(f if f.exists() else ROOT / f"data/raw/{lg.lower()}_player_box_{y}.parquet")
            boxes(b[b.season_type != 1] if lg == "NBA" else b, "NBA" if lg == "NBA" else None, y, lg)
    for f in sorted(RAW.glob("G*.json")):
        d = json.loads(f.read_text())
        g = pd.DataFrame(d["rowSet"], columns=d["headers"]).rename(columns=str.lower)
        rows.append(g.assign(id="GL" + g.player_id.astype(str), name=g.player_name.map(key), src="GL", lg="G League", y=float(f.name[1:5]) + 1)[C + ["id", "name", "src", "lg", "y"]])
    for f in sorted((ROOT / "data/raw/gleague").glob("*.json"))[:1]:
        boxes(pd.DataFrame(json.loads(f.read_text())[0]), "G League", 2027, "GL27")
    for c, lg in (("E", "EuroLeague"), ("U", "EuroCup")):
        for f in sorted(RAW.glob(f"{c}20*.json")):
            rows.append(pd.DataFrame([{"min": p["minutesPlayed"], "pts": p["pointsScored"], "fgm": p["twoPointersMade"] + p["threePointersMade"], "fga": p["twoPointersAttempted"] + p["threePointersAttempted"],
                                       "ftm": p["freeThrowsMade"], "fta": p["freeThrowsAttempted"], "oreb": p["offensiveRebounds"], "reb": p["totalRebounds"], "ast": p["assists"], "stl": p["steals"],
                                       "blk": p["blocks"], "tov": p["turnovers"], "pf": p["foulsCommited"], "id": "EL" + p["player"]["code"], "name": key(" ".join(p["player"]["name"].split(",")[::-1])),
                                       "src": "EL", "lg": lg, "y": float(f.name[1:5]) + 1} for p in json.loads(f.read_text())["players"]]))

    def feed(games, y):
        rows.append(pd.DataFrame([{**{c: p.get(c) or 0 for c in C}, "id": g["comp"] + key(p["name"]), "name": key(p["name"]), "src": g["comp"], "lg": g["comp"], "y": y}
                                  for g in ({**g, "comp": "CEBL" if g["comp"].startswith("CEBL") else g["comp"]} for g in games) for t in g["teams"] for p in t["players"] if p["min"] > 0]))

    for f in glob.glob(str(ROOT / "data/raw/games/last_*.json")):
        feed(json.loads(Path(f).read_text()), 2026.5 if os.path.basename(f) == "last_CEBL.json" else 2027.)
    for c, y in CEBL.items():
        feed([{**json.loads(Path(f).read_text()), "comp": "CEBL"} for f in glob.glob(str(ROOT / f"data/raw/games/genius_CEBL_{c}/*.json"))], y + .5)
    d = pd.concat(rows, ignore_index=True).groupby(["id", "name", "src", "lg", "y"], as_index=False)[C].sum()
    d[C] = d[C].astype(float)
    d = d[(d.lg != "Germany Cup") & (d["min"] > 0)]
    d = d.join(pace(d, ["lg", "y"]), on=["lg", "y"])
    d["gs"] = POSS * gmsc(d) / (d["min"] * d.pace)
    # past U SPORTS seasons have only points, rebounds, assists and shooting: estimate game score from those
    f = d[(d["min"] >= 200) & (d.fga > 0)]
    X = lambda p, r, a, ts: np.c_[np.ones(len(p)), p, r, a, ts, p * ts / 50]
    per = POSS / (f["min"] * f.pace)
    B = np.linalg.lstsq(X(f.pts * per, f.reb * per, f.ast * per, (50 * f.pts / (f.fga + .44 * f.fta)).clip(20, 80)), f.gs, rcond=None)[0]
    up = POSS / d[d.lg == "U SPORTS"].pace.iloc[0]
    h = pd.DataFrame([{"name": k.split("|")[1], "y": float(x["y"][:4]) + 1, "min": x["gp"] * x["mpg"], "p": up * x["ppg"] / x["mpg"], "r": up * x["rpg"] / x["mpg"], "a": up * x["apg"] / x["mpg"], "ts": x["ts"]}
                      for k, v in json.loads((ROOT / "data/careers_usports.json").read_text()).items() for x in v["seasons"] if x.get("mpg") and x.get("ts") and x["y"] < "2026"])
    h["gs"] = X(h.p, h.r, h.a, h.ts.clip(20, 80)) @ B
    d = pd.concat([d, h.assign(id="U SPORTS" + h.name, src="U SPORTS", lg="U SPORTS")[["id", "name", "src", "lg", "y", "min", "gs"]]], ignore_index=True)
    return d[(d["min"] >= 60) & d.name.str.contains(" ")]


def moves(d):
    amb = d.groupby(["src", "name"]).id.nunique()
    amb = set(amb[amb > 1].reset_index().name)  # two people with one name: never linked across sources
    out = []
    for nm, g in d.groupby("name"):
        R = g.to_dict("records") if len(g) > 1 else []
        for a in R:
            for b in R:
                gap, ca, cb = b["y"] - a["y"], a["lg"] in COLLEGE, b["lg"] in COLLEGE
                if a is b or not 0 <= gap <= 1 or (gap == 0 and (a["lg"] >= b["lg"] or ca != cb)) or (a["id"] != b["id"] and nm in amb) or (b["lg"].startswith("NCAA") and not ca):
                    continue
                out.append((nm, a["lg"], b["lg"], gap, a["gs"], b["gs"], a["min"], b["min"], ca and cb))
    return pd.DataFrame(out, columns=["name", "a", "b", "gap", "ya", "yb", "ma", "mb", "col"])


def fit(p, lgs, mu):
    ya = ((p.ma * p.ya + K * p.a.map(mu)) / (p.ma + K)).where(p.gap > 0, p.ya)
    w, r, at = 1 / (6 + 900 / p.ma + 900 / p.mb), np.arange(len(p)), {x: i for i, x in enumerate(lgs)}
    X = np.zeros((len(p), len(lgs) + 2))
    X[r, p.a.map(at)] += 1
    X[r, p.b.map(at)] -= 1
    X[:, at["NBA"]] = 0  # the NBA is zero; every other league is measured from it
    X[:, -2], X[:, -1] = p.gap * p.col, p.gap * ~p.col.astype(bool)
    return np.linalg.solve(X.T @ (X * w.values[:, None]) + np.eye(X.shape[1]) / 100, X.T @ (w * (p.yb - ya)))


def predict(p, c, lgs, mu):
    at = {x: c[i] if x != "NBA" else 0 for i, x in enumerate(lgs)}
    return (p.ma * p.ya + K * p.a.map(mu)) / (p.ma + K) + p.a.map(at) - p.b.map(at) + p.gap * np.where(p.col, c[-2], c[-1])


def stretch(p, c, lgs, mu):
    """How much of a player's edge over his league carries over when he moves UP by D: edge * (b0 + b1 * D), plus k0 + k1 * D.
    Without this, stars of weak leagues come out too high and their role players too low."""
    at = {x: c[i] if x != "NBA" else 0 for i, x in enumerate(lgs)}
    edge = (p.ma * (p.ya - p.a.map(mu))) / (p.ma + K)
    step = p.a.map(at) - p.b.map(at)
    return edge, (-step).clip(lower=0), p.a.map(mu) + step + p.gap * np.where(p.col, c[-2], c[-1])


def fit_stretch(p, c, lgs, mu):
    p = p[(p.a != p.b) & (p.ma >= 200) & (p.mb >= 200)]
    e, D, base = stretch(p, c, lgs, mu)
    w = np.sqrt(1 / (7 + 985 / p.ma + 985 / p.mb))
    X = np.c_[np.ones(len(p)), D, e, e * D]
    return np.linalg.lstsq(X * w.values[:, None], (p.yb - base) * w, rcond=None)[0]


def worth(gs, L, S, edge_kept=1.):
    """A game score (per 75 possessions) in league L on the NBA's scale."""
    k1, b0, b1 = S["stretch"]
    D = -L["d"]
    return L["mean"] + L["d"] + k1 * D + (1 + b1 * D / b0) * edge_kept * (gs - L["mean"])


def main():
    if "--pull" in sys.argv:
        pull()
    d = lines()
    p, rng = moves(d), np.random.default_rng(0)
    mu = d.groupby("lg")[["gs", "min"]].apply(lambda g: float(np.average(g.gs, weights=g["min"])))
    lgs, names = sorted(set(p.a) | set(p.b)), p.name.unique()
    # test on players the fit has not seen
    fold, held = p.name.map(dict(zip(names, rng.integers(0, 5, len(names))))), []
    for f in range(5):
        t = p[(fold == f) & (p.a != p.b) & (p.ma >= 200) & (p.mb >= 200)]
        c = fit(p[fold != f], lgs, mu)
        k = fit_stretch(p[fold != f], c, lgs, mu)
        e, D, base = stretch(t, c, lgs, mu)
        held.append(t.assign(flat=predict(t, c, lgs, mu), hat=base + k[0] + k[1] * D + e * (k[2] + k[3] * D), up=D >= 2, edge=e))
    t = pd.concat(held)
    shr = (t.ma * t.ya + K * t.a.map(mu)) / (t.ma + K)
    miss = lambda x: round(float((x - t.yb).abs().mean()), 2)
    test = {"moves": len(t), "model": miss(t.hat), "without_stretch": miss(t.flat), "stars_up_bias": round(float((t.hat - t.yb)[t.up & (t.edge > 4)].mean()), 2), "same_numbers": miss(shr), "league_average": miss(t.b.map(mu))}
    # spread of one player's true level around his rating: error = a + b/min before + b/min after
    A = np.c_[np.ones(len(t)), 1 / t.ma + 1 / t.mb]
    va, vb = np.linalg.lstsq(A, (t.hat - t.yb) ** 2, rcond=None)[0]
    sd = np.sqrt(np.clip(A @ [va, vb], 1, None))
    test["inside_80"] = round(float(((t.hat - t.yb).abs() < 1.28 * sd).mean()), 2)
    c, boot = fit(p, lgs, mu), []
    for _ in range(300):
        n = pd.Series(rng.choice(names, len(names))).value_counts()
        boot.append(fit(p.loc[np.repeat(p.index, p.name.map(n).fillna(0).astype(int))], lgs, mu))
    k = fit_stretch(p, c, lgs, mu)
    lo, hi = np.percentile(np.array(boot), [10, 90], axis=0)
    mv = p[p.a != p.b]
    who = pd.concat([mv[["a", "name"]].set_axis(["lg", "name"], axis=1), mv[["b", "name"]].set_axis(["lg", "name"], axis=1)]).groupby("lg").name.nunique()
    out = {x: {"d": round(0. if x == "NBA" else c[i], 2), "lo": round(0. if x == "NBA" else lo[i], 2), "hi": round(0. if x == "NBA" else hi[i], 2), "movers": int(who.get(x, 0)), "mean": round(mu[x], 2)} for i, x in enumerate(lgs)}
    OUT.write_text(json.dumps({"made": time.strftime("%Y-%m-%d"), "K": K, "stretch": [round(float(x), 3) for x in k[1:]], "var": [round(float(va), 2), round(float(vb), 1)], "test": test, "leagues": out}, indent=1))
    print(test, "var", va, vb, "stretch", k)
    for x, v in sorted(out.items(), key=lambda i: -i[1]["d"]):
        print(f"{x:14} {v['d']:6} [{v['lo']}, {v['hi']}]  {v['movers']} players, league average {v['mean']}")


if __name__ == "__main__":
    main()
