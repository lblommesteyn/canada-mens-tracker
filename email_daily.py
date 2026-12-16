"""Morning email: yesterday's games for every Canadian on the site, best performances first, and tonight's games.

  python email_daily.py --dry-run    writes email.html, sends nothing
  python email_daily.py              sends through Gmail. Needs GMAIL_ADDRESS, GMAIL_APP_PASSWORD and EMAIL_TO (comma-separated)
"""
import datetime as dt
import html
import json
import os
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
URL = os.environ.get("SITE_URL", "")
ORDER = ["NBA", "G League", "Overseas", "NCAA", "U SPORTS"]
TO = ZoneInfo("America/Toronto")
e = html.escape


def level(s):
    return "NBA" if s.startswith("NBA-") else "G League" if s.startswith("GLeague-") else "NCAA" if s.startswith("NCAA-") else "U SPORTS" if s.startswith("U SPORTS") else "Overseas"


def gmsc(g):
    return (g["pts"] + 0.4 * g["fgm"] - 0.7 * g["fga"] - 0.4 * (g["fta"] - g["ftm"]) + 0.7 * g["oreb"] + 0.3 * (g["reb"] - g["oreb"]) + g["stl"] + 0.7 * g["ast"] + 0.7 * g["blk"] - 0.4 * g["pf"] - g["tov"])


def build():
    t = (ROOT / "docs" / "index.html").read_text()
    d = json.JSONDecoder().raw_decode(t, t.index("const DATA = ") + 13)[0]
    day = (dt.date.fromisoformat(d["built"]) - dt.timedelta(days=1)).isoformat()
    rows = [(p, g) for p in d["players"] for g in p.get("games", []) if g["d"] == day]
    pool = {i for v in d["groups"].values() for i in v["ids"]}
    names = {p["name"] for i, p in enumerate(d["players"]) if i in pool}
    nice = dt.date.fromisoformat(day).strftime("%A, %B %-d")
    td = 'style="padding:5px 8px;border-bottom:1px solid #eadfe0;font-size:13px"'
    team = lambda p, g: g.get("team") or next((s["team"] for s in p["seasons"] if s["key"] == g["s"]), "")
    out = [f'<div style="font-family:Arial,sans-serif;color:#1b1517;max-width:720px"><h2 style="color:#c00a22;margin:0 0 4px">Canadian men: {nice}</h2><p style="margin:0 0 14px">{len(rows)} games.'
           + (f' <a href="{URL}#yesterday" style="color:#c00a22">Open the tracker</a>' if URL else "") + "</p>"]
    if d.get("stale"):
        out.append(f'<p style="background:#fbefd6;padding:8px 10px">Not updated today: {e(", ".join(d["stale"]))}. Those leagues may be missing games.</p>')
    if rows:
        out.append("<h3 style='margin:14px 0 4px'>Best performances</h3><ol style='margin:0 0 10px;padding-left:20px'>" + "".join(
            f"<li style='margin:3px 0'><b>{e(p['name'])}</b> ({e(team(p, g))}): {g['pts']} pts, {g['reb']} reb, {g['ast']} ast, {g['fgm']}-{g['fga']} FG</li>" for p, g in sorted(rows, key=lambda x: -gmsc(x[1]))[:5]) + "</ol>")
    for lv in ORDER:
        rs = sorted((x for x in rows if level(x[1]["s"]) == lv), key=lambda x: -x[1]["pts"])
        if rs:
            out.append(f"<h3 style='margin:18px 0 4px'>{lv}</h3><table style='border-collapse:collapse;width:100%'><tr style='background:#7a0814;color:#fff;text-align:left;font-size:12px'>"
                       + "".join(f"<th style='padding:5px 8px'>{h}</th>" for h in ("Player", "Team", "Result", "MIN", "PTS", "REB", "AST", "FG", "3P")) + "</tr>"
                       + "".join(f"<tr><td {td}>{'★ ' if p['name'] in names else ''}<b>{e(p['name'])}</b></td><td {td}>{e(team(p, g))}</td><td {td}>{g['wl']} {g['sc']} {g['ha']} {e(g['oppab'] or g['opp'])}</td><td {td}>{g['min']}</td><td {td}><b>{g['pts']}</b></td><td {td}>{g['reb']}</td><td {td}>{g['ast']}</td><td {td}>{g['fgm']}-{g['fga']}</td><td {td}>{g['tpm']}-{g['tpa']}</td></tr>" for p, g in rs) + "</table>")
    tonight = {}
    for p in d["players"]:
        for t0, lg, me, op, ha in p.get("next") or []:
            w = dt.datetime.fromisoformat(t0.replace("Z", "+00:00")).astimezone(TO)
            if w.date().isoformat() == d["built"]:
                tonight.setdefault((w, lg, me, op, ha), []).append(p["name"])
    if tonight:
        out.append("<h3 style='margin:18px 0 4px'>Today's games</h3>" + "".join(f"<p style='margin:3px 0;font-size:13px'>{'Time TBA' if (k[0].astimezone(dt.timezone.utc).hour, k[0].minute) == (16, 59) else k[0].strftime('%-I:%M %p')} {e(k[1])}: <b>{e(', '.join(v))}</b>, {e(k[2])} {k[4]} {e(k[3])}</p>" for k, v in sorted(tonight.items(), key=lambda x: x[0][0])))
    out.append("<p style='font-size:11px;color:#6c6064;margin-top:16px'>★ = in a national team group. Times are Toronto time.</p></div>")
    return f"Canadian men: {len(rows)} games, {nice}", "".join(out)


if __name__ == "__main__":
    subject, body = build()
    (ROOT / "email.html").write_text(body)
    if "--dry-run" in sys.argv:
        print("wrote email.html:", subject)
    else:
        m = EmailMessage()
        m["Subject"], m["From"] = subject, os.environ["GMAIL_ADDRESS"]
        m["To"] = os.environ["GMAIL_ADDRESS"]
        m["Bcc"] = os.environ["EMAIL_TO"]
        m.set_content("Open in an HTML email app.")
        m.add_alternative(body, subtype="html")
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
            s.login(os.environ["GMAIL_ADDRESS"], os.environ["GMAIL_APP_PASSWORD"])
            s.send_message(m)
        print("sent:", subject)
