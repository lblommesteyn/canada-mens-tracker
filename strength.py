"""How hard each league is to produce in, from everyone (any nationality) who played in more than one. One-off job: python strength.py
Writes data/league_strength.json and data/last_season.json. build.py uses them for the league table and the player rating.

Measure: game score per 75 possessions, so fast and slow leagues compare. Every pair of back-to-back (or same-season) lines is used, and most
pairs are players who STAYED in their league: they show how much a player normally improves at each year of experience, and how far a hot or
cold season falls back. What a mover gains or loses beyond that is the league. The fit is robust, so a few wrong matches cannot move it.
People are linked by id where possible; by name only when the name is unique and the career makes sense (moves()).
The past seasons come from data/raw/strength (pull(), and history.py usports_all for U SPORTS)."""
import glob
import json
import html
import os
import re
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
K, POSS, LAST = 300, 75, .3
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


def plain(s):
    return re.sub(r"[^a-z]", "", str(s).lower().replace("state", "st"))


def usports_past():
    """Season totals for every U SPORTS player from the saved archive pages, with year of eligibility and the schools listed before this one."""
    out = []
    text = lambda x: html.unescape(re.sub(r"<[^>]+>", "", x)).replace("\xa0", " ").strip()
    for f in sorted((RAW / "usports").glob("20*.html")):
        t, y = f.read_text(), int(f.name[:4]) + 1
        info = {}
        for row in re.split(r"<tr", t[t.find("Player roster"):t.find("Game results")], flags=re.I):
            m, c = re.search(r"Person=([a-z0-9.'-]+)", row), [text(x) for x in re.split(r"<t[dh][^>]*>", row, flags=re.I)[1:]]
            if m and len(c) >= 7:
                info[key(c[1])] = (m[1], int(c[4]) if c[4].isdigit() else 0, c[6])
        a = t.find("Overall scoring summary")
        for row in re.split(r"<tr", t[a:t.find("Season scoring summary", a)] if a > 0 else "", flags=re.I):
            c = [text(x) for x in re.split(r"<t[dh][^>]*>", row, flags=re.I)[1:]]
            if len(c) < 19 or c[0] == "Player" or c[0].startswith("*"):
                continue
            two = lambda i: [feeds.n(x) for x in (c[i].split("-") + ["0"])[:2]]
            n = lambda i: feeds.n(c[i])
            who, elig, prior = info.get(key(c[0]), (key(c[0]), 0, ""))
            out.append({"id": "US" + who, "name": key(c[0]), "src": "U SPORTS", "lg": "U SPORTS", "y": float(y), "gp": n(1), "min": n(2), "fgm": two(6)[0], "fga": two(6)[1], "ftm": two(8)[0], "fta": two(8)[1],
                        "oreb": two(10)[0], "reb": n(11), "pf": n(13), "ast": n(14), "tov": n(15), "blk": n(16), "stl": n(17), "pts": n(18), "elig": elig, "prior": plain(prior)})
    return pd.DataFrame(out)


def lines(floor=60):
    """One row per player per league per season. y is the year the season ends; CEBL summers are y.5."""
    conf = json.loads((ROOT / "data" / "ncaa_conferences.json").read_text())
    b = pd.read_parquet(ROOT / "data/raw/ncaa_player_box_2026.parquet")
    n = b.groupby(["team_id", "team_location"]).game_id.nunique().reset_index()
    lv = {int(t): tier(c) for t, c in conf.items()} | {int(r.team_id): tier("", r.team_location) for r in n[n.game_id >= 20].itertuples() if str(int(r.team_id)) not in conf}
    where = dict(zip(b.team_id, b.team_location))
    rows, schools = [], {}  # schools: NCAA teams each name played for

    def boxes(b, lg, y, who):
        b = b.rename(columns=BOX)
        for c in C:
            b[c] = pd.to_numeric(b[c], errors="coerce").fillna(0)
        b = b[b["min"] > 0].assign(lg=lg if isinstance(lg, str) else b.team_id.map(lv), y=float(y), name=b.athlete_display_name.fillna("").map(key), src=who)
        if who == "NCAA":
            for n, x in set(zip(b.name, b.team_id.map(where))):
                schools.setdefault(n, set()).add(plain(x))
        b = b[b.lg.notna()]
        rows.append(b.assign(id=who + b.athlete_id.astype(int).astype(str), gp=1)[C + ["gp", "id", "name", "src", "lg", "y"]])

    for lg in ("NBA", "NCAA"):
        for y in range(2019, 2028):
            f = RAW / f"{lg}_{y}.parquet"
            b = pd.read_parquet(f if f.exists() else ROOT / f"data/raw/{lg.lower()}_player_box_{y}.parquet")
            boxes(b[b.season_type != 1] if lg == "NBA" else b, "NBA" if lg == "NBA" else None, y, lg)
    for f in sorted(RAW.glob("G*.json")):
        d = json.loads(f.read_text())
        g = pd.DataFrame(d["rowSet"], columns=d["headers"]).rename(columns=str.lower)
        rows.append(g.assign(id="GL" + g.player_id.astype(str), name=g.player_name.map(key), src="GL", lg="G League", y=float(f.name[1:5]) + 1)[C + ["gp", "id", "name", "src", "lg", "y"]])
    for f in sorted((ROOT / "data/raw/gleague").glob("*.json"))[:1]:
        boxes(pd.DataFrame(json.loads(f.read_text())[0]), "G League", 2027, "GL27")
    for c, lg in (("E", "EuroLeague"), ("U", "EuroCup")):
        for f in sorted(RAW.glob(f"{c}20*.json")):
            rows.append(pd.DataFrame([{"min": p["minutesPlayed"], "pts": p["pointsScored"], "fgm": p["twoPointersMade"] + p["threePointersMade"], "fga": p["twoPointersAttempted"] + p["threePointersAttempted"],
                                       "ftm": p["freeThrowsMade"], "fta": p["freeThrowsAttempted"], "oreb": p["offensiveRebounds"], "reb": p["totalRebounds"], "ast": p["assists"], "stl": p["steals"],
                                       "blk": p["blocks"], "tov": p["turnovers"], "pf": p["foulsCommited"], "gp": p["gamesPlayed"], "id": "EL" + p["player"]["code"], "name": key(" ".join(p["player"]["name"].split(",")[::-1])),
                                       "src": "EL", "lg": lg, "y": float(f.name[1:5]) + 1} for p in json.loads(f.read_text())["players"]]))

    def feed(games, y):
        rows.append(pd.DataFrame([{**{c: p.get(c) or 0 for c in C}, "gp": 1, "id": g["comp"] + key(p["name"]), "name": key(p["name"]), "src": g["comp"], "lg": g["comp"], "y": y}
                                  for g in ({**g, "comp": "CEBL" if g["comp"].startswith("CEBL") else g["comp"]} for g in games) for t in g["teams"] for p in t["players"] if p["min"] > 0]))

    for f in glob.glob(str(ROOT / "data/raw/games/last_*.json")):
        feed(json.loads(Path(f).read_text()), 2026.5 if os.path.basename(f) == "last_CEBL.json" else 2027.)
    for c, y in CEBL.items():
        feed([{**json.loads(Path(f).read_text()), "comp": "CEBL"} for f in glob.glob(str(ROOT / f"data/raw/games/genius_CEBL_{c}/*.json"))], y + .5)
    us = usports_past()
    ids = {n: g.id.iloc[0] for n, g in us.groupby("name") if g.id.nunique() == 1}
    d = pd.concat(rows + [us], ignore_index=True)
    now = (d.src == "U SPORTS") & ~d.id.str.startswith("US")
    d.loc[now, "id"] = d.name[now].map(ids).fillna("USnew " + d.name[now])
    d[["elig", "prior"]] = d[["elig", "prior"]].fillna({"elig": 0, "prior": ""})
    d = d.groupby(["id", "name", "src", "lg", "y"], as_index=False).agg({**dict.fromkeys(C + ["gp"], "sum"), "elig": "max", "prior": "max"})
    d[C] = d[C].astype(float)
    d = d[(d.lg != "Germany Cup") & (d["min"] > 0)]
    d = d.join(pace(d, ["lg", "y"]), on=["lg", "y"])
    d["gs"] = POSS * gmsc(d) / (d["min"] * d.pace)
    d["exp"] = experience(d)
    d["schools"] = d.name.map(schools)
    return d[(d["min"] >= floor) & d.name.str.contains(" ")]


def experience(d):
    """Years in college so far (1 to 4, 0 when unknown), or "pro". U SPORTS uses eligibility; NCAA counts seasons since the player first appeared."""
    first = d[d.src == "NCAA"].groupby("id").y.min()
    e = pd.Series("pro", index=d.index, dtype=object)
    n = d.src == "NCAA"
    yr = d.y[n] - d.id[n].map(first) + 1
    e[n] = np.where(d.id[n].map(first) <= 2019, 0, yr.clip(1, 4)).astype(int)
    u = d.src == "U SPORTS"
    e[u] = d.elig[u].clip(0, 4).astype(int)
    return e


def shared_names(d):
    """Names that belong to two people: never linked across sources. Either one source lists two of them, or one person would have had to be in two
    places at once (college and the pros, or a full NBA season and an overseas one: the Suns' Devin Booker and the EuroLeague's Devin Booker)."""
    n = d.groupby(["src", "name"]).id.nunique()
    bad = set(n[n > 1].reset_index().name)
    w = d[d.y % 1 == 0]
    n = w.groupby("name").src.nunique()
    for nm, g in w[w.name.isin(n[n > 1].index)].groupby("name"):
        both = 0
        for _, k in g.groupby("y"):
            col, nba, far = k.lg.isin(COLLEGE), k.gp[k.lg == "NBA"].sum(), k.gp[~k.lg.isin(COLLEGE | {"NBA", "G League"})].sum()
            both += nba >= 20 and far >= 15
            if (col.any() and not col.all()) or (nba >= 45 and far >= 8) or both >= 3:
                bad.add(nm)
    return bad


def moves(d):
    amb = shared_names(d)
    out = []
    for nm, g in d.groupby("name"):
        R = g.to_dict("records") if len(g) > 1 else []
        school = [x["y"] for x in R if x["lg"] in COLLEGE]
        early_pro = school and any(x["y"] < max(school) for x in R if x["lg"] not in COLLEGE and x["src"] != "CEBL")
        for a in R:
            for b in R:
                gap, sa, sb = b["y"] - a["y"], a["src"], b["src"]
                ca, cb = a["lg"] in COLLEGE, b["lg"] in COLLEGE
                if a is b or not 0 <= gap <= 1 or (gap == 0 and (a["lg"] >= b["lg"] or ca != cb)):
                    continue
                if a["id"] != b["id"]:
                    if {a["lg"], b["lg"]} == {"U SPORTS", "NBA"} or nm in amb or (sb == "NCAA" and not ca):  # pros do not go back to the NCAA
                        continue
                    if (ca or cb) and early_pro:  # a pro before his last college season is another person
                        continue
                    if {sa, sb} == {"NCAA", "U SPORTS"}:  # a transfer counts only when the U SPORTS roster names the NCAA school
                        u, v = (a, b) if sa == "U SPORTS" else (b, a)
                        if gap == 0 or sa != "NCAA" or not any(s and s in u["prior"] for s in (v["schools"] or [])):
                            continue
                out.append((nm, a["lg"], b["lg"], gap, a["gs"], b["gs"], a["min"], b["min"], ca and cb, f"{'C' if cb else 'P'}{int(a['exp'])}" if ca else "pro", a["min"] / a["gp"], b["min"] / b["gp"]))
    return pd.DataFrame(out, columns=["name", "a", "b", "gap", "ya", "yb", "ma", "mb", "col", "dev", "mpga", "mpgb"])


DEV = ["pro"] + [f"{s}{i}" for s in "CP" for i in range(5)]  # growth over one year: college year i to college (C) or to the pros (P)


def fit(p, lgs, mu, k=K):
    """Coefficients: one per league (NBA = 0), then one year of growth for each stage in DEV."""
    ya = ((p.ma * p.ya + k * p.a.map(mu)) / (p.ma + k)).where(p.gap > 0, p.ya)
    w, r, at, dv = 1 / (6 + 900 / p.ma + 900 / p.mb), np.arange(len(p)), {x: i for i, x in enumerate(lgs)}, {x: len(lgs) + i for i, x in enumerate(DEV)}
    X = np.zeros((len(p), len(lgs) + len(DEV)))
    X[r, p.a.map(at)] += 1
    X[r, p.b.map(at)] -= 1
    X[:, at["NBA"]] = 0  # the NBA is zero; every other league is measured from it
    X[r, p.dev.map(dv)] = p.gap
    y, c, v = (p.yb - ya).values, None, w.values
    for _ in range(4):  # robust: pairs that fit very badly count for less
        c = np.linalg.solve(X.T @ (X * v[:, None]) + np.eye(X.shape[1]) / 100, X.T @ (v * y))
        e = np.abs(y - X @ c) * np.sqrt(w.values)
        v = w.values * np.minimum(1, 1.5 / np.maximum(e, 1e-9))
    return c


def grow(p, c, lgs):
    return p.gap * p.dev.map({x: c[len(lgs) + i] for i, x in enumerate(DEV)})


def predict(p, c, lgs, mu):
    at = {x: c[i] if x != "NBA" else 0 for i, x in enumerate(lgs)}
    return (p.ma * p.ya + K * p.a.map(mu)) / (p.ma + K) + p.a.map(at) - p.b.map(at) + grow(p, c, lgs)


def stretch(p, c, lgs, mu):
    """How much of a player's edge over his league carries over when he moves UP by D: edge * (b0 + b1 * D), plus k0 + k1 * D.
    Without this, stars of weak leagues come out too high and their role players too low."""
    at = {x: c[i] if x != "NBA" else 0 for i, x in enumerate(lgs)}
    edge = (p.ma * (p.ya - p.a.map(mu))) / (p.ma + K)
    step = p.a.map(at) - p.b.map(at)
    return edge, (-step).clip(lower=0), p.a.map(mu) + step + grow(p, c, lgs)


def fit_stretch(p, c, lgs, mu):
    p = p[(p.a != p.b) & (p.ma >= 200) & (p.mb >= 200)]
    e, D, base = stretch(p, c, lgs, mu)
    w = np.sqrt(1 / (7 + 985 / p.ma + 985 / p.mb))
    X = np.c_[np.ones(len(p)), D, e, e * D]
    return np.linalg.lstsq(X * w.values[:, None], (p.yb - base) * w, rcond=None)[0]


def ncaa_games():
    """Check from outside the model: how U SPORTS teams did against NCAA Division I teams. {level: [games, average NCAA margin]}"""
    import rosters
    conf = json.loads((ROOT / "data" / "ncaa_conferences.json").read_text())
    b = pd.read_parquet(ROOT / "data/raw/ncaa_player_box_2026.parquet")
    n = b.groupby(["team_id", "team_location"]).game_id.nunique().reset_index()
    lv = {plain(q.team_location): tier(conf.get(str(int(q.team_id)), ""), q.team_location) for q in n[n.game_id >= 20].itertuples()}
    us, out = {plain(x) for x in rosters.SITES}, {}
    for f in sorted((RAW / "usports").glob("games_*.html")):
        t = f.read_text()
        for row in re.split(r"<tr", t[t.find("Comment"):], flags=re.I):
            c = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.split(r"<t[dh][^>]*>", row, flags=re.I)[1:]]
            i = next((i for i in range(len(c) - 3) if re.fullmatch(r"\d{2,3}", c[i + 1]) and re.fullmatch(r"\d{2,3}", c[i + 3])), None)
            if i is None or (plain(c[i]) in us) == (plain(c[i + 2]) in us):
                continue
            won, gap = plain(c[i]) in us, int(c[i + 1]) - int(c[i + 3])
            x = lv.get(plain(c[i + 2] if won else c[i]))
            if x:
                out.setdefault(x, []).append(-gap if won else gap)
    return {k: [len(v), round(sum(v) / len(v), 1)] for k, v in out.items()}


def role_table(d, leagues, S):
    """For each season with 200+ minutes: the player's level from the season before (and, at LAST weight, the one before that) next to the minutes he then got."""
    amb = shared_names(d)
    d = d[d.lg.isin(leagues) & ~d.name.isin(amb)].copy()
    d["R"] = [worth(g, leagues[x], S) for g, x in zip(d.gs, d.lg)]
    d["R0"] = [worth(leagues[x]["mean"], leagues[x], S) for x in d.lg]
    d["M"] = d["min"] / d.gp + d.lg.map({k: v["m"] for k, v in leagues.items()})
    out = []
    for nm, g in d.groupby("name"):
        for t in g[g["min"] >= 200].itertuples():
            h = g[(g.y < t.y) & (g.y >= t.y - 1)]
            if not len(h) or h["min"].sum() < 150:
                continue
            cur, old = h[h.y == h.y.max()], g[(g.y < h.y.max()) & (g.y >= h.y.max() - 1)]
            out.append((nm, t.lg, t.y, t.M, t.min / t.gp, *blend(cur, old)))
    return pd.DataFrame(out, columns=["name", "lg", "y", "target", "mpg", "R", "M"])


def blend(cur, old):
    """League-adjusted production (pulled toward the league average) and league-adjusted minutes; the season before counts LAST as much."""
    w, v = cur["min"].sum(), LAST * old["min"].sum() if len(old) else 0
    s = lambda c: (cur["min"] * cur[c]).sum() + (LAST * (old["min"] * old[c]).sum() if len(old) else 0)
    return (s("R") + K * (cur["min"] * cur.R0).sum() / w) / (w + v + K), s("M") / (w + v)


def rank_match(t, h):
    """How well h orders the players of one league and season by the minutes they then played (1 = perfectly)."""
    s, n = 0., 0
    for _, g in t.assign(h=h).groupby(["lg", "y"]):
        if len(g) >= 25:
            s, n = s + g.h.rank().corr(g.mpg.rank()) * len(g), n + len(g)
    return round(s / n, 2)


def worth(gs, L, S, edge_kept=1.):
    """A game score (per 75 possessions) in league L on the NBA's scale."""
    k1, b0, b1 = S["stretch"]
    D = -L["d"]
    return L["mean"] + L["d"] + k1 * D + (1 + b1 * D / b0) * edge_kept * (gs - L["mean"])


LEVEL, TARGETS, KG = 10., ["NBA", "EuroLeague", "G League", "CEBL"], 5
_log, _exp = lambda x: np.log(np.clip(x, -1, None) + 2), lambda x: np.exp(np.clip(x, None, 4)) - 2


FAR = {"EuroLeague", "EuroCup", "Spain ACB", "Italy LBA", "Germany BBL", "ABA League", "Poland PLK", "UK SLB", "Sweden SBL", "Australia NBL", "Mexico LNBP"}


class PerGame:
    """What a game score PER GAME in one league becomes in another, so the job a player gets counts as much as how well he does it: NBA bench players
    start in Europe, and G League stars sit in the NBA. Players who moved up and hardly played are in. Works on log(score + 2): a score can shrink
    toward zero but not far below it. Same idea as fit(): stayers give growth and how far a season falls back, movers give the leagues."""

    def __init__(self, p, lgs, mu):
        self.lgs, self.mu, n = lgs, mu, len(lgs)
        at, dv = {x: i for i, x in enumerate(lgs)}, {x: n + i for i, x in enumerate(DEV)}
        ya, yb, r = self.before(p), _log(p.yb), np.arange(len(p))
        X = np.zeros((len(p), n + len(DEV)))
        X[r, p.a.map(at)] += 1
        X[r, p.b.map(at)] -= 1
        X[:, at["NBA"]] = 0
        X[r, p.dev.map(dv)] = p.gap
        w = (1 / (1 + 12 / p.ga + 12 / p.gb)).values
        v, y, v0 = w, (yb - ya).values, ((_log(p.yb) - _log(p.ya))[p.a == p.b] ** 2).mean() / 1.5
        for _ in range(4):
            c = np.linalg.solve(X.T @ (X * v[:, None]) + np.eye(X.shape[1]) / 100, X.T @ (v * y))
            v = w * np.minimum(1, 1.5 / np.maximum(np.abs(y - X @ c) * np.sqrt(w / v0), 1e-9))
        self.at, self.dv = {x: c[i] if x != "NBA" else 0. for i, x in enumerate(lgs)}, {x: c[n + i] for i, x in enumerate(DEV)}
        m = ((p.a != p.b) & (p.ga >= 5) & (p.gb >= 3)).values
        F, base = self.parts(p[m])
        q = np.sqrt(w[m])
        self.k = np.linalg.lstsq(F * q[:, None], (yb[m] - base) * q, rcond=None)[0]
        self.cal = np.polyfit(_exp(base + F @ self.k), p.yb[m], 1)
        q = p[m]
        q = q.assign(off=q.yb - self.predict(q, near=False), one=1 / q.groupby(["a", "b", "name"]).ya.transform("size"))
        self.moved = {x: (g.ya.values, g.off.values, g.one.values) for x, g in q.groupby(["a", "b"])}

    def before(self, p):
        return (p.ga * _log(p.ya) + KG * p.a.map(self.mu)) / (p.ga + KG)

    def parts(self, p, ya=None):
        step, edge = p.a.map(self.at) - p.b.map(self.at), (self.before(p) if ya is None else ya) - p.a.map(self.mu)
        dn, up = (-step).clip(lower=0), step.clip(lower=0)
        return np.c_[np.ones(len(p)), dn, up, edge, edge * dn, edge * up], p.a.map(self.mu) + step + p.gap * p.dev.map(self.dv)

    def predict(self, p, ya=None, near=True):
        """near: then lean on what happened to players with similar numbers who made this exact move (8 of them count as much as the model).
        Overseas leagues also lean, half as much, on players who made the same move from another overseas league."""
        F, base = self.parts(p, ya)
        out = np.polyval(self.cal, _exp(base + F @ self.k))
        if near:
            was = p.ya.values if ya is None else _exp(np.asarray(ya))
            for i, x in enumerate(zip(p.a, p.b)):
                up = dn = 0.
                for c in (FAR if x[0] in FAR and x[1] not in FAR - {"EuroLeague"} else {x[0]}):
                    if (c, x[1]) in self.moved:
                        y, off, one = self.moved[c, x[1]]
                        w = one * np.exp(-((y - was[i]) / 3) ** 2 / 2) * (1 if c == x[0] else .5)
                        up, dn = up + (w * off).sum(), dn + w.sum()
                out[i] += up / (dn + 8)
        return out


def per_game(rng):
    """The table on the Leagues page: what LEVEL a game becomes in each of TARGETS, and what happened to the players who made each move."""
    d = lines(15)
    d = d[d.gp >= 3].copy()
    d["gs"] = (gmsc(d) / d.gp).astype(float)
    p = moves(d)
    same = p[p.gap == 0]  # both leagues in one season: counts as a move each way
    p = pd.concat([p, same.rename(columns={"a": "b", "b": "a", "ya": "yb", "yb": "ya", "ma": "mb", "mb": "ma", "mpga": "mpgb", "mpgb": "mpga"})], ignore_index=True)
    p["ga"], p["gb"] = (p.ma / p.mpga).round(), (p.mb / p.mpgb).round()
    mu = _log(d.gs).groupby(d.lg).mean()
    mu.update(_log(d.gs[d.gp >= 10]).groupby(d.lg).mean())
    lgs, names = sorted(set(p.a) | set(p.b)), p.name.unique()
    fold, held = p.name.map(dict(zip(names, rng.integers(0, 5, len(names))))), []
    for f in range(5):
        t = p[(fold == f) & (p.a != p.b) & (p.ga >= 5) & (p.gb >= 3)]
        m = PerGame(p[fold != f], lgs, mu)
        held.append(t.assign(hat=m.predict(t), far=m.predict(t, near=False)))
    t = pd.concat(held)
    print("miss without leaning on the same move", (t.far - t.yb).abs().mean(), "with", (t.hat - t.yb).abs().mean())
    for a, b in (("EuroLeague", "NBA"), ("G League", "NBA"), ("NCAA high", "NBA"), ("NBA", "EuroLeague"), ("EuroCup", "EuroLeague")):
        g = t[(t.a == a) & (t.b == b) & t.ya.between(8, 13)]
        print(a, b, len(g), g[["ya", "yb", "far", "hat"]].mean().round(1).to_dict())
    test = {"moves": len(t), "miss": round(float((t.hat - t.yb).abs().mean()), 1), "same": round(float((t.ya - t.yb).abs().mean()), 1)}
    ask = pd.DataFrame([(a, b, 0., "pro") for b in TARGETS for a in lgs], columns=["a", "b", "gap", "dev"])
    say = lambda m: np.where(ask.a == ask.b, LEVEL, np.clip(m.predict(ask, pd.Series(_log(LEVEL), ask.index)), 0, None))
    val, boot = say(PerGame(p, lgs, mu)), []
    for _ in range(200):
        n = pd.Series(rng.choice(names, len(names))).value_counts()
        boot.append(say(PerGame(p.loc[np.repeat(p.index, p.name.map(n).fillna(0).astype(int))].reset_index(drop=True), lgs, mu)))
    lo, hi = np.percentile(boot, [10, 90], axis=0)
    one = t.groupby(["a", "b", "name"])[["ya", "yb", "mpga", "mpgb", "hat"]].mean().reset_index()  # each player once per move
    out = {}
    for i, q in enumerate(ask.itertuples()):
        g = one[(one.a == q.a) & (one.b == q.b)]
        out.setdefault(q.b, {})[q.a] = {"v": [round(float(x), 1) for x in (val[i], lo[i], hi[i])], "n": len(g), **({"was": [round(float(g[c].mean()), 1) for c in ("ya", "yb", "mpga", "mpgb", "hat")]} if len(g) >= 10 else {})}
    return {"level": LEVEL, "test": test, "to": out}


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
    # minutes: what a player's minutes are worth from league to league, the same way
    mm = d.assign(mpg=d["min"] / d.gp).groupby("lg").mpg.mean()
    cm = fit(p.assign(ya=p.mpga, yb=p.mpgb), lgs, mm)
    z = lambda v, x: round(0. if x == "NBA" else float(v), 2)
    out = {x: {"d": z(c[i], x), "lo": z(lo[i], x), "hi": z(hi[i], x), "m": z(cm[i], x), "movers": int(who.get(x, 0)), "mean": round(mu[x], 2), "seasons": int(np.floor(d.y[d.lg == x]).nunique())} for i, x in enumerate(lgs)}
    S = {"K": K, "stretch": [round(float(x), 3) for x in k[1:]]}
    # the player rating: next season's minutes, on the NBA's scale, from production and minutes now
    T = role_table(d, {x: v for x, v in out.items() if v["movers"] >= 9}, S)
    f5, hat, rate = T.name.map(dict(zip(T.name.unique(), rng.integers(0, 5, T.name.nunique())))), np.zeros(len(T)), T.R
    X = np.c_[np.ones(len(T)), T.R, T.M]
    for f in range(5):
        a = (f5 != f).values
        hat[~a] = X[~a] @ np.linalg.lstsq(X[a], T.target[a], rcond=None)[0]
    b = np.linalg.lstsq(X, T.target, rcond=None)[0]
    n = (T.lg == "NBA").values
    S["role"] = [round(float(x), 3) for x in b]
    S["role_sd"] = round(float((T.target - hat).std()), 1)
    test["role"] = {"players": len(T), "all": [rank_match(T, rate), rank_match(T, hat)], "nba": [rank_match(T[n], rate[n]), rank_match(T[n], hat[n])]}
    test["ncaa"] = ncaa_games()
    S["pergame"] = per_game(rng)
    for b, v in S["pergame"]["to"].items():
        print(b, {a: (x["v"], x["n"], x.get("was")) for a, x in sorted(v.items(), key=lambda i: -i[1]["v"][0])})
    print(S["pergame"]["test"])
    OUT.write_text(json.dumps({"made": time.strftime("%Y-%m-%d"), **S, "var": [round(float(va), 2), round(float(vb), 1)], "test": test, "growth": {x: round(float(c[len(lgs) + i]), 2) for i, x in enumerate(DEV)}, "leagues": out}, indent=1))
    # last season for the players on the site
    past, names = {}, {key(q["name"]) for q in json.loads((ROOT / "data" / "players.json").read_text())}
    amb = shared_names(d)
    for q in d[d.name.isin(names) & d.y.between(2025.5, 2026) & (d.src.isin(["NBA", "NCAA"]) | ~d.name.isin(amb))].itertuples():
        past.setdefault(q.id if q.src in ("NBA", "NCAA") else q.name, []).append([q.lg, q.y, round(q.min), int(q.gp), round(q.gs, 2)])
    (ROOT / "data" / "last_season.json").write_text(json.dumps(past, ensure_ascii=False))
    print(test, "var", va, vb, "stretch", k, "role", b)
    print("growth in one year:", dict(zip(DEV, c[len(lgs):].round(2))))
    for x, v in sorted(out.items(), key=lambda i: -i[1]["d"]):
        print(f"{x:14} {v['d']:6} [{v['lo']}, {v['hi']}]  {v['movers']} players, league average {v['mean']}, minutes {v['m']}, {v['seasons']} seasons")


if __name__ == "__main__":
    main()
