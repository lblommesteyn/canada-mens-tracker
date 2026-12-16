"""Hometowns and heights from the 48 U SPORTS schools' own roster pages -> data/usports_rosters.json.
U SPORTS box scores don't say where a player is from, and most teams have imports.  Usage: python rosters.py"""
import html
import json
import re
import sys
import time
from pathlib import Path

import requests

OUT = Path(__file__).parent / "data" / "usports_rosters.json"
UA = {"User-Agent": "mens-tracker/0.1"}
SITES = {"Laval": "rougeetor.ulaval.ca", "UQAM": "citadins.uqam.ca", "Concordia": "stingers.ca", "McGill": "mcgillathletics.ca", "Bishop's": "gaiters.ca",
         "StFX": "goxgo.ca", "Saint Mary's": "smu.prestosports.com", "Acadia": "acadiaathletics.ca", "Dalhousie": "daltigers.ca", "UNB": "goredsgo.ca",
         "UPEI": "gopanthersgo.ca", "Cape Breton": "gocapersgo.ca", "Memorial": "goseahawks.ca", "Carleton": "goravens.ca", "Ottawa": "teams.geegees.ca",
         "Queen's": "gogaelsgo.com", "Toronto": "varsityblues.ca", "TMU": "tmubold.ca", "York": "yorkulions.ca", "Laurentian": "luvoyageurs.com",
         "Nipissing": "nulakers.ca", "Ontario Tech": "goridgebacks.com", "Brock": "gobadgers.ca", "Guelph": "gryphons.ca",
         "Waterloo": "athletics.uwaterloo.ca", "Laurier": "laurierathletics.com", "McMaster": "marauders.ca", "Western": "westernmustangs.ca",
         "Windsor": "golancers.ca", "Algoma": "algomathunderbirds.ca", "Lakehead": "thunderwolves.ca", "UBC": "gothunderbirds.ca",
         "UBCO": "goheat.ca", "Victoria": "govikesgo.com", "UFV": "gocascades.ca", "Thompson Rivers": "gowolfpack.ca",
         "Trinity Western": "gospartans.ca", "UNBC": "unbctimberwolves.com", "Alberta": "bearsandpandas.ca", "MacEwan": "macewangriffins.ca",
         "Calgary": "godinos.com", "Mount Royal": "mrucougars.com", "Lethbridge": "gohorns.ca", "Saskatchewan": "huskies.usask.ca",
         "Regina": "reginacougars.com", "Brandon": "gobobcats.ca", "Manitoba": "gobisons.ca", "Winnipeg": "wesmen.ca"}
# schools whose roster is not at the usual Sidearm address (PrestoSports sites ask for 10 seconds between pages)
PRESTO = {"StFX", "Acadia", "Dalhousie", "UNB", "UPEI", "Cape Breton", "Memorial", "Carleton", "Ottawa", "Saint Mary's", "Laurentian", "Ontario Tech", "Lakehead", "MacEwan",
          "Laurier", "Brandon"}
PATHS = {"Guelph": ["/sports/basketball-men/roster"]}
PROV = r"(?:Ont(?:ario|\.)?|ON|Que(?:bec|\.)?|Québec|Qué\.?|QC|PQ|B\.?\s?C\.?|British Columbia|Alta\.?|Alberta|ALB|AB|Sask\.?|Saskatchewan|SK|Man\.?|Manitoba|MB|N\.?S\.?|Nova Scotia|N\.?B\.?|New Brunswick|N\.?L\.?|Nfld\.?|Newfoundland(?: and Labrador)?|P\.?E\.?I?\.?|Prince Edward Island|Yukon|YT|Nunavut|NU|Northwest Territories|N\.?W?\.?T\.?|Canada|CAN)"
IS_CAN = re.compile(r"(?:,|\(|\s)\s*" + PROV + r"\s*(?:\)|,|/|$)", re.I)
CITIES = re.compile(r"^(Winnipeg|Vancouver|Toronto|Montr[eé]al|Ottawa|Calgary|Edmonton|Halifax|Regina|Saskatoon|Mississauga|Brampton|Qu[eé]bec|Laval|Gatineau|Surrey|Burnaby|Abbotsford|Kelowna|Victoria|Scarborough|North York|Markham|Kitchener|Windsor|Brandon|Steinbach|Moncton|Fredericton|St\\. Hubert|Longueuil|L[eé]vis|Sherbrooke|Lasalle|Lachine|Nepean|Boucherville|Trois-Rivi[eè]res)$", re.I)


def is_canadian(home):
    home = re.split(r"\s*/\s*", re.sub(r"^/[^:]*:\s*", "", home))[0]  # "Moscow, RU / Prep School" -> "Moscow, RU"
    return bool(IS_CAN.search(" " + home) or CITIES.match(home.strip()))


clean = lambda x: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()


def photo(block, base):
    """First real headshot in a player's block (school sites lazy-load them)."""
    for src in re.findall(r'(?:data-src|data-lazy-src|src)="([^"]+?\.(?:jpe?g|png|webp)[^"]*)"', block, re.I):
        if not re.search(r"logo|placeholder|silhouette|default|icon|sponsor|blank", src, re.I):
            return requests.compat.urljoin(base, re.sub(r"width=\d+", "width=300", html.unescape(src)))
    return ""


def parse(t, base=""):
    out = {}
    # Sidearm sites: one block per player
    for b in re.split(r'(?=<li[^>]*class="sidearm-roster-player[ "])', t)[1:]:
        nm = re.search(r'class="sidearm-roster-player-name".*?<h3[^>]*>(.*?)</h3>', b, re.S) or re.search(r'<a[^>]*href="[^"]*/roster/[^"]*"[^>]*aria-label="([^"]+?)(?: - |")', b)
        ho, ht = re.search(r'class="sidearm-roster-player-hometown"[^>]*>(.*?)<', b, re.S), re.search(r'class="sidearm-roster-player-height"[^>]*>(.*?)<', b, re.S)
        if nm and ho:
            out.setdefault(clean(nm[1]), [clean(ho[1]), clean(ht[1]) if ht else "", photo(b, base)])
    # PrestoSports sites: a table with a Hometown column
    for tb in re.findall(r"<table.*?</table>", t, re.S):
        rows = re.findall(r"<tr.*?</tr>", tb, re.S)
        head = [clean(x).lower() for x in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", rows[0], re.S)] if rows else []
        hi = next((i for i, h in enumerate(head) if re.search("hometown|ville", h)), None)
        ni = next((i for i, h in enumerate(head) if re.search(r"^(full )?name|^nom|player", h)), None)
        ti = next((i for i, h in enumerate(head) if re.match(r"ht|height|taille", h)), None)
        if hi is None or ni is None:
            continue
        for r in rows[1:]:
            raw = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)
            c = [re.sub(r"^(Hometown|Ht\.?|Height)\s*:?\s*", "", clean(x)) for x in raw]
            if len(c) > max(hi, ni):
                a = re.search(r'aria-label="([^":]+)', raw[ni])
                name = a[1] if a else c[ni]
                w = name.split()
                if len(w) % 2 == 0 and w[:len(w) // 2] == w[len(w) // 2:]:  # the name is printed twice (photo + link)
                    name = " ".join(w[:len(w) // 2])
                out.setdefault(re.sub(r"\s*(?:jersey number|full bio).*$", "", html.unescape(name), flags=re.I), [c[hi], c[ti] if ti is not None and ti < len(c) else "", photo(r, base)])
    # "Name - View Full Bio" duplicates of the same player
    # newer PrestoSports sites: one card per player, "Hometown:" inside
    cards = re.split(r'(?=<span class="firstname)', t)
    for prev, b in zip(cards, cards[1:]):
        nm = re.match(r'<span class="firstname[^>]*>(.*?)</span>\s*<span class="lastname[^>]*>(.*?)</span>', b, re.S)
        ho, ht = re.search(r"Hometown:?\s*</span>(.*?)</li>", b, re.S), re.search(r"(?:Height|Ht\.?):?\s*</span>(.*?)</li>", b, re.S)
        if nm and ho:
            pic = photo("".join(re.findall(r"<img[^>]+>", prev[-2500:])[-1:]), base) if re.search(r"headshot|/images/", prev[-2500:]) else ""
            out.setdefault(clean(nm[1] + " " + nm[2]), [clean(ho[1]), clean(ht[1]) if ht else "", pic])
    tidy = {}
    for k, v in out.items():
        tidy.setdefault(re.sub(r"\s+", " ", re.sub(r" - View.*$", "", k)).strip(), v)
    return tidy


# Quebec schools put each player's details on his own page: (team page, link pattern, hometown pattern, height pattern)
PROFILES = {
    "Concordia": ("https://www.concordia.ca/stingers/mbasketball/roster.html", r"/stingers/mbasketball/players/[a-z0-9-]+\.html",
                  r"Hometown: (.+?) (?:>|<|High school|Previous)", r"Height: (\S+)"),
    "Laval": ("https://rougeetor.ulaval.ca/sports/basketball-masculin/alignement/", r"https://rougeetor\.ulaval\.ca/athletes/[a-z0-9-]+/",
              r"Ville natale (.+?) (?:Dernière équipe|Année|Nous joindre)", r"Taille (\S+)"),
}


def profiles(school, show=False):
    team, pat, home, height = PROFILES[school]
    out = {}
    page = requests.get(team, headers=UA, timeout=40)
    for link in dict.fromkeys(re.findall(pat, page.text)):
        time.sleep(1)
        r = requests.get(requests.compat.urljoin(team, link), headers=UA, timeout=40)
        r.encoding = "utf-8"
        t = clean(re.sub(r"<script.*?</script>|<style.*?</style>", "", r.text, flags=re.S))
        m, ht = re.search(home, t), re.search(height, t)
        if show and not m:
            print(link, t[-1500:])
            return out
        if m:
            out[re.sub(r".*/|\.html|/$", "", link.rstrip("/")).replace("-", " ").title()] = [m[1].strip(" <"), ht[1] if ht else "", photo(re.sub(r"<header.*?</header>", "", r.text, flags=re.S), r.url)]
    return out


PROV_CODE = [(r"Ont(?:ario|\.)?", "ON"), (r"Que(?:bec|\.)?|Québec|Qué\.?|PQ|P\.Q\.", "QC"), (r"B\.\s?C\.?|British Columbia", "BC"), (r"Alta\.?|Alberta|ALB|Alb\.", "AB"),
             (r"Sask\.?|Saskatchewan", "SK"), (r"Man\.?|Manitoba", "MB"), (r"N\.\s?S\.?|Nova Scotia", "NS"), (r"N\.\s?B\.?|New Brunswick", "NB"),
             (r"N\.?L\.|Nfld\.?|NF|Newfoundland(?: and Labrador)?", "NL"), (r"P\.?E\.?I\.?|P\.E\.|Prince Edward Island", "PE")]


def tidy_home(home):
    """"Oshawa, Ont. / Some High School" -> "Oshawa, ON"; ESPN's old PQ -> QC."""
    h = re.split(r"\s*/\s*", re.sub(r"^/[^:]*:\s*", "", home or ""))[0].strip(" ,<")
    h = re.sub(r",?\s*\(?(?:Canada|CAN)\)?$", "", h) or h
    h = re.sub(r"\s*\((.+)\)$", r", \1", h)
    for pat, code in PROV_CODE:
        n = re.sub(rf"(?:,\s*|\s+)(?:{pat})$", f", {code}", h, flags=re.I)
        if n != h:
            return n
    return h


# usportshoops.ca (Martin Timmerman's U SPORTS archive) for schools whose own site is closed to us or gives no hometown
ARCHIVE = {"Saint Mary's": "Saint+Marys", "UQAM": "UQAM"}


def archive(school):
    r = requests.get(f"https://usportshoops.ca/history/teamseason.php?Season=2026-27&Gender=MBB&Team={ARCHIVE[school]}", headers=UA, timeout=40)
    r.encoding = "utf-8"
    out = {}
    for row in re.split(r"<tr", r.text, flags=re.I):
        c = [clean(x) for x in re.split(r"<t[dh][^>]*>", row, flags=re.I)[1:]]
        i = next((i for i, x in enumerate(c) if re.fullmatch(r"Guard|Forward|Wing|Post|Garde|Ail[iï]?[eè]re?|Ailier|Ailière|Pivot|Cent(?:er|re)|[GFC](?:/[GFC])?", x)), None)  # No, Player, Pos, Ht, Elig, Hometown
        if i and len(c) > i + 3:
            name = next((x for x in reversed(c[:i]) if x), "")
            if name and c[i + 3]:
                out.setdefault(name, [c[i + 3], c[i + 1].replace("-", "'") + '"' if c[i + 1] else ""])
    return out


def main():
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    only = sys.argv[1:]
    for school, host in SITES.items():
        if only and school not in only:
            continue
        got, note = profiles(school) if school in PROFILES else archive(school) if school in ARCHIVE else {}, ""
        usual, presto = "/sports/mens-basketball/roster", "/sports/mbkb/2026-27/roster"
        for path in PATHS.get(school) or ([] if got else [presto, usual] if school in PRESTO else [usual, presto]):
            try:
                r = requests.get(f"https://{host}{path}", headers=UA, timeout=40)
            except requests.RequestException as e:
                note = type(e).__name__
                continue
            note = f"HTTP {r.status_code}"
            r.encoding = "utf-8"
            if r.status_code == 200 and (got := parse(r.text, r.url)):
                break
            time.sleep(10)
        if len(got) >= 6:
            old[school] = got
        print(f"{school:16}{len(got):3} players, {sum(is_canadian(v[0]) for v in got.values()):3} from Canada" + (f"   ({note})" if not got else ""))
    OUT.write_text(json.dumps(old, ensure_ascii=False, indent=0))


if __name__ == "__main__":
    main()
