# Canadian Men's Basketball Tracker

Every Canadian man in the NBA, G League, NCAA D-I, U SPORTS, the CEBL and 13 overseas leagues: yesterday's box scores, a national team watchlist, form, upcoming games, player comparison, percentiles, measurables, career history and shot charts. The men's version of Canada Basketball's [SWNT Tracker](https://github.com/Canada-Basketball/SWNT_Tracker), whose page template and build code it adapts. Open sources only: no subscriptions, keys or logins.

GitHub Actions (`.github/workflows/daily.yml`) rebuilds and publishes the site every morning. To run it by hand: Actions tab, "Daily refresh", Run workflow. On a computer:

```
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
mkdir -p data/raw && tar -xzf data/seed.tar.gz      # season so far, so the first run is quick
.venv/bin/python build.py                           # writes docs/index.html
```

## Change what's on the site

| File | What it does |
|---|---|
| `data/groups.json` | The Watchlist groups (senior pool, age groups). Add or remove names here. `tags` on the senior pool says which Canada Basketball announcement named each player; add a new block for each new roster. `prospects` holds school, position, height (inches) and plans for players not yet in a covered league |
| `data/prep_teams.json` | Which schedule page belongs to each youth player's school. In `groups.json`, `"ok": 1` means the school is confirmed for this season |
| `data/extra.json` | `[{"name": "..."}]` Canadians to add when their league doesn't list nationality |
| `data/exclude.json` | Names to leave out: plays for another country, or shares a Canadian's name |
| `data/not_same_player.json` | A CEBL pro and a U SPORTS player who only share a name |
| `data/measurables_by_hand.json` | `{"Name": {"ht": 75, "wt": 195, "dob": "1998-03-27", "src": "FIBA"}}` height in inches |
| `data/overseas_matches.json` | Written by the build: every overseas and CEBL match and why it was made |

## Morning email

Off until these repository secrets exist: `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` (a Gmail app password) and `EMAIL_TO` (comma-separated). Every run attaches a preview (`email-preview` under Artifacts).

## Depth chart

Inside Watchlist, or `#depth`. Built by the page from listed position and height (guards under 6'8", wings, bigs 6'9" and up), then sorted by league level (`TIER` in `template.html`) and minutes.

## Sources

| Coverage | Source | Shot charts |
|---|---|---|
| NBA, NCAA D-I | ESPN via SportsDataverse, recent gaps straight from ESPN | yes |
| G League | ESPN | yes |
| U SPORTS | usportshoops.ca, Martin Timmerman's archive (en.usports.ca refuses GitHub's servers; 3 seconds between pages) | no |
| CEBL (last summer), UK, Sweden, Iceland, Romania | Genius LiveStats public game files | yes |
| EuroLeague, EuroCup | EuroLeague's public API | yes |
| Germany BBL + Cup | easycredit-bbl.de | yes |
| Spain ACB, Italy LBA, Poland PLK, ABA League, Mexico LNBP, Australia NBL | league websites | no |

**Not covered:** France, Turkey, Greece, Israel, Japan, Lithuania, Belgium/Netherlands, Basketball Champions League, Spain's second division, JUCO, D-II, D-III, NAIA.

**Height and weight** use the most recent source that has them, and the page names it: current team, earlier ESPN rosters and profiles, EuroLeague and G League registrations, NBA records, the U SPORTS archive (usportshoops.ca), Draft Combine, Wikidata.

**Percentiles** compare a player with every regular in his own league (10+ minutes, a quarter of the league's most games), not only Canadians. Counting stats are per 36 minutes. They say nothing about how strong the league is.

`prep.py` collects scores for the youth groups' high school and prep teams (MaxPreps, OSBA's ticker).

## Now and then

- `python rosters.py`: U SPORTS hometowns and photos. Run at the start of the season and after winter additions.
- `python history.py`: past seasons, combine, birth dates. Run once a season, or one job at a time (`usports`, `cebl`, `europe`, `espn`, `combine`, `bio`).
- **Next season:** update `SEASON` and `START` in `feeds.py`, `SEASON` and `SOURCES` in `build.py`, and the competition ids in `feeds.py` and `upcoming.py`.

`check.py` stops a broken build from replacing the live site. If a league's site is down, its last good data is used and the page says so.

## League strength and Canada games
- `python history.py usports_all` saves every U SPORTS player's past seasons (about 290 pages, slowly); add a season to its list each spring.
- `python strength.py` refits how hard each league is and how players are rated (`data/league_strength.json`, `data/last_season.json`); add `--pull` the first time to download past seasons. Run it a few times a season; the daily build only reads the saved file. The Leagues page uses `PerGame` (what a game score per game becomes in another league, minutes included); names shared by two people are dropped by `shared_names()`.
- `canada.py` reads Canada's qualifier scores and leaders from Wikipedia on every build. `data/canada_olympics.json` is saved once from ESPN. FIBA's own site is not used: its terms do not allow copying its statistics.
