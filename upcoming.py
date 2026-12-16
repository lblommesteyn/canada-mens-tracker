"""Games in the next 8 days, from each league's own schedule: [{"t": UTC time, "lg", "home", "away"}].
Team names are the ones the box scores use, so players can be matched to their next games."""
import datetime as dt
import json
import re
from zoneinfo import ZoneInfo

import feeds as F

DAYS = 8
NOW = dt.datetime.now(dt.timezone.utc)
END = NOW + dt.timedelta(days=DAYS)
utc = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
ESPN = {"NCAA": ("mens-college-basketball", {"groups": 50, "limit": 500}), "NBA": ("nba", {}), "G League": ("nba-development", {})}


def espn(lg):
    slug, extra = ESPN[lg]
    for i in range(DAYS + 1):
        day = (NOW.astimezone(ZoneInfo("America/New_York")) + dt.timedelta(days=i)).strftime("%Y%m%d")
        for e in F.get(f"https://site.api.espn.com/apis/site/v2/sports/basketball/{slug}/scoreboard", params={"dates": day, **extra}).json().get("events", []):
            c = {x["homeAway"]: x["team"] for x in e["competitions"][0]["competitors"]}
            if e["status"]["type"]["state"] == "pre":
                yield utc(e["date"]), c["home"]["displayName"], c["away"]["displayName"], lg


def euroleague(code, lg):
    for g in F.get(f"{F.EL}/{code}/seasons/{code}2026/games").json()["data"]:
        if not g.get("played"):
            yield utc(g["utcDate"]), g["local"]["club"]["name"], g["road"]["club"]["name"], lg


def acb():
    t = F.rsc(F.get("https://acb.com/es/liga/calendario").text)
    teams = F.after(t, '"teams":', t.rindex('"teams":', 0, t.index('"rounds":[')))
    name = lambda ref: teams[int(ref.rsplit(":", 1)[1])]["fullName"]
    for h, a, when, st in re.findall(r'"homeTeam":"([^"]*teams:\d+)","awayTeam":"([^"]*teams:\d+)",.{0,80}?"startDateTime":"([^"]*)","matchStatus":"([^"]*)"', t):
        if st != "FINALIZED" and when:
            yield utc(when), name(h), name(a), "Spain ACB"


def lba():
    shown = {int(i) for i in re.findall(r"/game/(\d+)/", F.get("https://www.legabasket.it/").text)}
    for gid in range(min(shown), max(shown) + 17):  # the home page shows one round; game numbers run on into the next two
        m = (F.lba_page(f"https://www.legabasket.it/game/{gid}/x").get("game") or {}).get("match")
        if not m:
            continue
        if str(m["game_status"]) != "2" and m.get("h_team_name"):
            yield utc(m["match_datetime"]), m["h_team_name"], m["v_team_name"], "Italy LBA"


def bbl():
    sched = json.loads((F.CACHE / "bbl_schedule.json").read_text())
    for gid, when in sched.items():
        if when != "2099" and utc(when) < END:
            t = F.get(f"https://www.easycredit-bbl.de/spiele/{gid}").text
            g = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S)[1])["props"]["pageProps"]["initialGameData"]
            yield utc(g["scheduledTime"]), g["homeTeam"]["name"], g["guestTeam"]["name"], "Germany BBL"


def plk():
    t = F.rsc(F.get("https://plk.pl/terminarz").text)
    for m in re.finditer(r'\{"id":"(\d+)","seasonId":"\d+","league"', t):
        g = F.decode_at(t, m.start())
        if not g.get("isFinished") and g.get("date"):
            yield utc(g["date"]), g["homeTeam"]["name"], g["guestTeam"]["name"], "Poland PLK"


def aba():
    for row in re.findall(r"<tr>.*?</tr>", F.get("https://www.aba-liga.com/calendar/26/1/").text, re.S):
        nm = re.search(r'class="hidden-xs">.*?<a[^>]*>(.*?)<span>:</span>(.*?)</a>', row, re.S)
        d = re.search(r"(\d\d)\.(\d\d)\.(\d{4})\s+(\d\d):(\d\d)", row)
        if nm and d:
            yield dt.datetime(int(d[3]), int(d[2]), int(d[1]), int(d[4]), int(d[5]), tzinfo=ZoneInfo("Europe/Belgrade")), nm[1].strip(), nm[2].strip(), "ABA League"


def hosted(org, cid, lg, tz):
    page = F.get(f"{F.HOSTED}/{org}/en/competition/{cid}/schedule?roundNumber=-1").text
    for b in re.split(r'(?=<div class="match-wrap )', page)[1:]:
        w = re.search(r'match-time"><h6>[^<]*</h6><span>([^<]+)', b)
        names = re.findall(r'team-name-full">([^<]+)<', b)
        if "STATUS_COMPLETE" not in b[:80] and w and len(names) >= 2:
            yield dt.datetime.strptime(w[1].strip(), "%b %d, %Y, %I:%M %p").replace(tzinfo=ZoneInfo(tz)), names[0].strip(), names[1].strip(), lg


def romania():
    t = F.rsc(F.get("https://www.romania.basketball/campionat-masculin/liga-nationala-de-baschet-masculin").text)
    for m in re.finditer(r'"matches":(?=\[\{"id":\d)', t):
        for g in F.decode_at(t, m.end()):
            if g["state"] == "scheduled" and isinstance(g["home"], dict) and isinstance(g["away"], dict):
                yield utc(g["startsAt"]), g["home"]["name"], g["away"]["name"], "Romania LNBM"


def nbl():
    for m in F.nbl_schedule():
        if m["phase"] != "complete":
            yield dt.datetime.fromtimestamp(m["starts_at_ms"] / 1000, dt.timezone.utc), m["home"]["name"], m["away"]["name"], "Australia NBL"


def usports():
    t = F.get(f"{F.USPORTS}/sports/mbkb/2026-27/schedule").text
    seen = set()
    for label, d in re.findall(r'aria-label="([^"]*Basketball event[^"]*)"[^>]*href="[^"]*boxscores/(\d{8})_', t):
        m = re.search(r"event: \w+ \d+ ([\d:]+ [AP]M): (.+?) (?:at|vs\.?) (.+?):", label.replace("&#39;", "'").replace("&#x27;", "'"))
        if not m:
            continue
        when, away, home = m.groups()
        if (d, home, away) in seen:
            continue
        seen.add((d, home, away))
        try:
            tm = dt.datetime.strptime(f"{d} {when.strip()}", "%Y%m%d %I:%M %p")
        except ValueError:
            continue
        yield tm.replace(tzinfo=ZoneInfo("America/Toronto")), home.replace("&#39;", "'"), away.replace("&#39;", "'"), "U SPORTS"


JOBS = {"NCAA": lambda: espn("NCAA"), "NBA": lambda: espn("NBA"), "G League": lambda: espn("G League"), "EuroLeague": lambda: euroleague("E", "EuroLeague"),
        "EuroCup": lambda: euroleague("U", "EuroCup"), "Spain ACB": acb, "Italy LBA": lba, "Germany BBL": bbl, "Poland PLK": plk, "ABA League": aba,
        "UK SLB": lambda: hosted("SLB", "49597", "UK SLB", "Europe/London"), "Sweden": lambda: hosted("SBF", "48974", "Sweden SBL", "Europe/Stockholm"),
        "Iceland": lambda: hosted("KKI", "49040", "Iceland Urvalsdeild", "Atlantic/Reykjavik"), "Romania LNBM": romania, "Australia NBL": nbl, "U SPORTS": usports}


def collect():
    out = []
    for name, fn in JOBS.items():
        try:
            gs = [{"t": t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "lg": lg, "home": h, "away": a} for t, h, a, lg in fn() if NOW < t < END]
        except Exception as e:  # noqa: BLE001 - a missing schedule never stops the build
            if name == "U SPORTS":
                out += [g for g in F.usports_file()["ahead"] if NOW.strftime("%Y-%m-%dT%H:%MZ") < g["t"] < END.strftime("%Y-%m-%dT%H:%MZ")]
            print(f"  schedule {name}: FAILED ({type(e).__name__}: {str(e)[:120]})")
            continue
        out += gs
        print(f"  schedule {name}: {len(gs)} games", f"e.g. {gs[0]['t']} {gs[0]['away']} at {gs[0]['home']}" if gs else "")
    return sorted(out, key=lambda g: g["t"])


if __name__ == "__main__":
    collect()
