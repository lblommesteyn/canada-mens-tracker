"""Schedules and scores for the high school and prep teams of the youth groups (data/groups.json -> data/prep_teams.json).

  US schools   MaxPreps team schedule pages
  Ontario      OSBA: its schedule pages load in the browser only, but every page carries a ticker with about the last
               and next week of games, so results are collected day by day and kept in data/raw/prep_osba.json
Team results only: these sources have no open box scores."""
import datetime as dt
import html
import json
import re
import time
from pathlib import Path

import feeds as F

ROOT = Path(__file__).parent
KEEP, SEED = ROOT / "data" / "raw" / "prep_osba.json", ROOT / "data" / "prep_osba.json"
OSBA = "https://www.ontariosba.ca"
MP = "https://www.maxpreps.com"
MEN = {"OSBA Mens", "Trillium Mens", "Trillium+ Mens"}


def year(month):
    return 2026 if month >= 8 else 2027


def maxpreps(path):
    t = F.get(f"{MP}/{path}/basketball/schedule/").text
    time.sleep(2)
    games, seen = [], set()
    for row in re.findall(r"<tr[^>]*>.*?</tr>", t, re.S):
        when = re.search(r'aria-label="(\d+)/(\d+)(?: (\d+:\d+[ap]m))? (vs|@|at) ([^"]+)"', row)
        if not when:
            continue
        res = re.search(r'aria-label="([WLT]) (\d+)-(\d+)', row)
        day = dt.date(year(int(when[1])), int(when[1]), int(when[2])).isoformat()
        opp = html.unescape(when[5]).strip(" *")
        if (day, opp) in seen:
            continue
        seen.add((day, opp))
        g = {"d": day, "tm": when[3] or "", "ha": "vs" if when[4] == "vs" else "@", "opp": opp}
        if res:  # MaxPreps prints the winner's score first
            hi, lo = sorted((int(res[2]), int(res[3])), reverse=True)
            g.update(r=res[1], sc=f"{hi}-{lo}" if res[1] == "W" else f"{lo}-{hi}")
        games.append(g)
    return sorted(games, key=lambda g: g["d"])


def osba():
    """{game id: {...}} from the ticker, added to everything collected before."""
    old = {}
    for f in (SEED, KEEP):
        if f.exists():
            old.update(json.loads(f.read_text()))
    t = F.get(OSBA + "/").text
    mon = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
    for c in t.split('<div class="game-ticker-card">')[1:]:
        txt = lambda cls: [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(rf'class="{cls}"[^>]*>(.*?)</(?:div|span)>', c, re.S)]
        div, teams, scores = txt("game-ticker-division"), txt("game-ticker-team"), txt("game-ticker-score")
        m, d, gid = txt("game-ticker-month"), txt("game-ticker-day-date"), re.search(r"/game/view/(\d+)", c)
        if not (div and div[0] in MEN and len(teams) == 2 and m and d and gid):
            continue
        mo = mon[m[0][:3]]
        g = {"d": dt.date(year(mo), mo, int(d[0])).isoformat(), "tm": (txt("game-ticker-time-value") or [""])[0], "div": div[0], "teams": teams}
        if txt("game-ticker-status")[:1] == ["Final"] and len(scores) == 2 and scores != ["0", "0"]:
            g["sc"] = [int(x) for x in scores]
        old[gid[1]] = g
    KEEP.parent.mkdir(parents=True, exist_ok=True)
    KEEP.write_text(json.dumps(old, ensure_ascii=False, indent=0))
    return old


def collect():
    """{team: {"league", "link", "games": [...], "note"}} for data/prep_teams.json."""
    conf, out, tick = json.loads((ROOT / "data" / "prep_teams.json").read_text()), {}, None
    for team, c in conf.items():
        f = ROOT / "data" / "raw" / "prep" / (re.sub(r"\W+", "_", team) + ".json")
        try:
            if "maxpreps" in c:
                gs, link = maxpreps(c["maxpreps"]), f"{MP}/{c['maxpreps']}/basketball/schedule/"
            else:
                tick = osba() if tick is None else tick
                gs, link = [], OSBA
                for g in tick.values():
                    if c["osba"] in g["teams"] and g["div"] == c["div"]:
                        i = g["teams"].index(c["osba"])
                        x = {"d": g["d"], "tm": g["tm"], "ha": "vs", "opp": g["teams"][1 - i]}
                        if "sc" in g:
                            a, b = g["sc"][i], g["sc"][1 - i]
                            x.update(r="W" if a > b else "L", sc=f"{a}-{b}")
                        gs.append(x)
                gs.sort(key=lambda g: g["d"])
            if not gs:
                raise ValueError("no games")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps([gs, link], ensure_ascii=False))
        except Exception as e:  # noqa: BLE001 - keep the last good copy
            print(f"  prep {team}: {type(e).__name__}: {str(e)[:90]}" + (", using the last copy" if f.exists() else ""))
            if not f.exists():
                continue
            gs, link = json.loads(f.read_text())
        out[team] = {"league": c["league"], "link": link, "games": gs, **({"note": c["note"]} if c.get("note") else {})}
        print(f"  prep {team}: {sum('r' in g for g in gs)} results, {sum('r' not in g for g in gs)} to come")
    return out


if __name__ == "__main__":
    for k, v in collect().items():
        print(k, v["games"][-3:])
