"""U SPORTS' site turns GitHub's servers away, so its games are refreshed from a normal computer and pushed:

  .venv/bin/python update_usports.py          new box scores and the next 45 days of games -> data/usports_games.json.gz
  git commit -am "U SPORTS update" && git push   then run "Daily refresh" (or wait for the morning)
"""
import datetime as dt
import gzip
import json
from pathlib import Path

import feeds
import upcoming

if __name__ == "__main__":
    games = feeds.usports()
    ahead = [{"t": t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "lg": lg, "home": h, "away": a}
             for t, h, a, lg in upcoming.usports() if upcoming.NOW < t < upcoming.NOW + dt.timedelta(days=45)]
    out = {"asof": dt.date.today().isoformat(), "games": games, "ahead": ahead}
    (Path(__file__).parent / "data" / "usports_games.json.gz").write_bytes(gzip.compress(json.dumps(out, ensure_ascii=False).encode(), mtime=0))
    print(f"{len(games)} games, last {max(g['d'] for g in games)}; {len(ahead)} games coming up")
