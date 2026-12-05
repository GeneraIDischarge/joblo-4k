"""JoBlo 4K Blu-ray pages -> TMDB match -> MDBList static list, NEWEST FIRST.
Covers START_MONTH up to LOOKAHEAD_DAYS days ahead of today. When anything changes,
the list is cleared and re-added newest -> oldest so the order is stored in the list itself."""
import os, re, json, sys, time, datetime as dt
import requests
from bs4 import BeautifulSoup

TMDB_KEY = os.environ["TMDB_API_KEY"]
MDB_KEY = os.environ["MDBLIST_API_KEY"]
LIST_NAME = os.environ.get("MDBLIST_LIST_NAME", "Latest 4K Blu-ray Releases")
START = os.environ.get("START_MONTH", "2026-01")
LOOKAHEAD_DAYS = int(os.environ.get("LOOKAHEAD_DAYS", "10"))
ADD_DELAY = float(os.environ.get("ADD_DELAY", "1.1"))
EXTRA_MIN_VOTES = int(os.environ.get("EXTRA_MIN_VOTES", "1000"))   # how popular a blu-ray.com-only title must be
BLURAY_LISTS = [   # blu-ray.com 4K lists used as a second source (newest releases + coming soon)
    "https://www.blu-ray.com/movies/search.php?action=search&ultrahd=1&sortby=releasetimestamp",
    "https://www.blu-ray.com/movies/movies.php?show=comingsoon&ultrahd=1",
]
EXTRA_TAG = "[blu-ray.com] "
RELEASES_URL = "https://www.releases.com/calendar/tv-series_movies_4k-blu-ray"   # third source
RELEASES_TAG = "[releases.com] "
HDD_URL = "https://ultrahd.highdefdigest.com/releasedates.html"                 # fourth source
HDD_TAG = "[highdefdigest] "
TMDB_TAG = "[tmdb] "                                                            # fifth source
EXTRA_TAGS = [EXTRA_TAG, RELEASES_TAG, HDD_TAG, TMDB_TAG]                       # priority order
# Releases you add yourself: ("YYYY-MM-DD", "Title (year)"). Treated exactly like a JoBlo listing.
MANUAL_ADDS = [
    ("2026-12-08", "Jerry Maguire (1996)"),
]

CACHE_FILE, OVERRIDE_FILE = "cache.json", "overrides.json"
SYNCED = "__synced__"
MDB = "https://api.mdblist.com"
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
# Built-in fixes: JoBlo typos, shortened titles, wrong-version matches and box sets
# that TMDB can't work out by itself. Box sets are put in 4K-release order automatically.
FIXES = {
    "The Flinstones: Collector's Edition 4K": {"type": "movie", "imdb": "tt0109813"},
    "Exaclibur (Limited Edition)": {"type": "movie", "imdb": "tt0082348"},
    "The Walk (4K)": {"type": "movie", "imdb": "tt10374610"},
    "Memoris of a Geisha": {"type": "movie", "search": "Memoirs of a Geisha"},
    "Project Hail Mry Steelbook (4K)": {"type": "movie", "search": "Project Hail Mary"},
    "Ia This Thing On? (4K)": {"type": "movie", "search": "Is This Thing On?"},
    "Safe (The Criterion Collection) (4K)": {"type": "movie", "search": "Safe", "year": 1995},
    "Hairspray (4K) (The Criterion Collection)": {"type": "movie", "search": "Hairspray", "year": 1988},
    "Piranha (4K) (Steelbook)": {"type": "movie", "search": "Piranha", "year": 1978},
    "Abandon Ship!": {"type": "movie", "search": "Abandon Ship!", "year": 1957},
    "Steven Spielberg: The Spotlight Collection": {"films": [
        {"search": "War of the Worlds", "year": 2005},
        {"search": "Saving Private Ryan", "year": 1998},
        {"search": "Schindler's List", "year": 1993},
        {"search": "Jurassic Park", "year": 1993},
        {"search": "E.T. the Extra-Terrestrial", "year": 1982},
        {"search": "Raiders of the Lost Ark", "year": 1981},
        {"search": "Close Encounters of the Third Kind", "year": 1977},
        {"search": "Jaws", "year": 1975}
    ]},
    "Kung Fu Panda 4-Movie Collection": {"films": [
        {"search": "Kung Fu Panda 4", "year": 2024},
        {"search": "Kung Fu Panda 3", "year": 2016},
        {"search": "Kung Fu Panda 2", "year": 2011},
        {"search": "Kung Fu Panda", "year": 2008}
    ]},
    "Mortal Kombat Kollection (4K)": {"films": [
        {"search": "Mortal Kombat: Annihilation", "year": 1997},
        {"search": "Mortal Kombat", "year": 1995}
    ]},
    "John Singleton's Hood Trilogy": {"films": [
        {"search": "Baby Boy", "year": 2001},
        {"search": "Poetic Justice", "year": 1993},
        {"search": "Boyz n the Hood", "year": 1991}
    ]},
    "Rob Zombie's Firefly Trilogy": {"films": [
        {"search": "3 from Hell", "year": 2019},
        {"search": "The Devil's Rejects", "year": 2005},
        {"search": "House of 1000 Corpses", "year": 2003}
    ]},
    "A Nightmare on Elm Street 7-Film Steelbook Library Case": {"films": [
        {"search": "Wes Craven's New Nightmare", "year": 1994},
        {"search": "Freddy's Dead: The Final Nightmare", "year": 1991},
        {"search": "A Nightmare on Elm Street: The Dream Child", "year": 1989},
        {"search": "A Nightmare on Elm Street 4: The Dream Master", "year": 1988},
        {"search": "A Nightmare on Elm Street 3: Dream Warriors", "year": 1987},
        {"search": "A Nightmare on Elm Street 2: Freddy's Revenge", "year": 1985},
        {"search": "A Nightmare on Elm Street", "year": 1984}
    ]},
    "Aces Go Places Collection (4K)": {"films": [
        {"search": "Aces Go Places V: The Terracotta Hit", "year": 1989},
        {"search": "Aces Go Places IV: You Never Die Twice", "year": 1986},
        {"search": "Aces Go Places III: Our Man from Bond Street", "year": 1984},
        {"search": "Aces Go Places II", "year": 1983},
        {"search": "Aces Go Places", "year": 1982}
    ]},
    "Deathstalker Triple Feature": {"films": [
        {"search": "Deathstalker", "year": 2025},
        {"search": "Deathstalker II", "year": 1987},
        {"search": "Deathstalker", "year": 1983}
    ]},
    "Tiger On The Beat I & II (4K)": {"films": [
        {"search": "Tiger on the Beat 2", "year": 1990},
        {"search": "Tiger on the Beat", "year": 1988}
    ]},
    "Prison on Fire 1 & 2": {"films": [
        {"search": "Prison on Fire II", "year": 1991},
        {"search": "Prison on Fire", "year": 1987}
    ]},
    "I'll Remind You of Everything: The Films of Mike Mills": {"films": [
        {"search": "C'mon C'mon", "year": 2021},
        {"search": "20th Century Women", "year": 2016},
        {"search": "Beginners", "year": 2011}
    ]},
    "Essential Holiday 4-Film Collection": {"films": [
        {"search": "The Polar Express", "year": 2004},
        {"search": "Elf", "year": 2003},
        {"search": "National Lampoon's Christmas Vacation", "year": 1989},
        {"search": "A Christmas Story", "year": 1983}
    ]},
}

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
DATE_RE = re.compile(r"^([A-Za-z]{3})[A-Za-z]*\.?\s+(\d{1,2})$")


def load(path, default):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def save(cache):
    with open(CACHE_FILE, "w") as f:
        json.dump(cache, f, indent=2, ensure_ascii=False)


def month_urls(cutoff):
    y, m = map(int, START.split("-"))
    while (y, m) <= (cutoff.year, cutoff.month):
        yield y, m, f"https://www.joblo.com/new-movies/{y}/{m:02d}/4k-blu-ray/date/"
        m += 1
        if m > 12:
            m, y = 1, y + 1


def to_date(year, text):
    m = DATE_RE.match(text.strip())
    if not m or m.group(1).lower() not in MONTHS:
        return None
    try:
        return dt.date(year, MONTHS[m.group(1).lower()], int(m.group(2)))
    except ValueError:
        return None


def dedupe(pairs):
    seen, out = set(), []
    for d, t in pairs:
        if t and t not in seen:
            seen.add(t)
            out.append((d, t))
    return out


STOP_HEADINGS = ("popular news", "win joblo swag", "shop merch", "top 10 movies", "breaking news")


def parse_html(html, year):
    soup = BeautifulSoup(html, "html.parser")
    cur, out = None, []
    for h in soup.find_all("h2"):
        a = h.find("a", href=True)
        text = h.get_text(" ", strip=True)
        if a:
            if cur and text:
                out.append((cur, text))
        else:
            if text.lower() in STOP_HEADINGS:
                cur = None
                continue
            d = to_date(year, text)
            if d:
                cur = d
    return dedupe(out)


SKIP_TEXT = ("prev", "next", "quick links", "search")


def parse_markdown(md, year):
    """Reads the reader-proxy text. A date heading ('## Dec 8') starts a day; any link
    after it (heading or plain line) is a release until a non-listing section starts."""
    cur, out = None, []
    for line in md.splitlines():
        s = line.strip()
        if not s or s.startswith("!") or s.startswith("[!"):
            continue
        h = re.match(r"^#+\s*(.+)$", s)
        body = h.group(1).strip() if h else s
        body = re.sub(r"^[*\-]\s+", "", body)
        t = re.match(r"^\[([^\]]+)\]\((https?://[^)\s]*)[^)]*\)\s*$", body)
        if t:
            text = t.group(1).strip()
            if cur and not text.lower().startswith("http") and text.lower() not in SKIP_TEXT:
                out.append((cur, text))
            continue
        plain = body.strip("*_ ").lower()
        if plain in STOP_HEADINGS:
            cur = None
            continue
        d = to_date(year, body.strip("*_ "))
        if d:
            cur = d
    return dedupe(out)


def debug_sample(md):
    """Print the lines around the release listing so a 0-title page can be diagnosed."""
    lines = [l.strip() for l in md.splitlines() if l.strip()]
    start = 0
    for i, l in enumerate(lines):
        if l.lower().startswith("sort") or "by release date" in l.lower():
            start = i
            break
    print("  --- sample of what the reader returned ---")
    for l in lines[start:start + 20]:
        print("   |", l[:140])
    print("  --- end sample ---")


def fetch(url, headers=None, timeout=60):
    try:
        r = requests.get(url, headers=headers or {}, timeout=timeout)
        return r.status_code, r.text
    except Exception as e:
        return None, str(e)


def scrape_month(year, url):
    """Tries several ways to read the page and uses the first one that finds releases."""
    from urllib.parse import quote
    ways = [
        ("direct", url, BROWSER, "html"),
        ("reader-text", "https://r.jina.ai/" + url, {"X-No-Cache": "true"}, "md"),
        ("reader-html", "https://r.jina.ai/" + url,
         {"X-Return-Format": "html", "X-No-Cache": "true"}, "html"),
        ("allorigins", "https://api.allorigins.win/raw?url=" + quote(url, safe=""), BROWSER, "html"),
        ("codetabs", "https://api.codetabs.com/v1/proxy/?quest=" + url, BROWSER, "html"),
    ]
    last_text = ""
    for rnd in range(2):
        for name, u, hdr, kind in ways:
            if name == "direct" and rnd > 0:
                continue
            code, text = fetch(u, hdr)
            if code != 200:
                print(f"  {name}: status {code}")
                time.sleep(2)
                continue
            items = parse_html(text, year) if kind == "html" else parse_markdown(text, year)
            if not items and kind == "html":
                items = parse_markdown(text, year)
            if items:
                print(f"  {name}: {len(items)} titles")
                return items
            print(f"  {name}: page read but 0 titles (length {len(text)})")
            last_text = text if len(text) > len(last_text) else last_text
            time.sleep(3)
        if rnd == 0:
            time.sleep(20)
    if last_text:
        debug_sample(last_text)
    return []


def clean(raw):
    year = None
    m = re.search(r"\((\d{4})\)", raw)
    if m:
        year = int(m.group(1))
    t = re.sub(r"\([^)]*\)", " ", raw)
    num = r"(?:\d+|One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten)"
    is_tv = bool(re.search(r"complete (series|\w+ season)|\bseasons?\s+" + num + r"\b|tv series", t, re.I))
    t = re.sub(r"[:\-–]?\s*(The )?Complete (Series|\w+ Season).*$", "", t, flags=re.I)
    t = re.sub(r"\s*[:\-–,]?\s*Seasons?\s+" + num + r"(?:\s*(?:-|&|and|to)\s*" + num + r")?\b.*$", "", t, flags=re.I)
    if " - " in t:
        t = t.split(" - ")[0]
    t = re.sub(r"\b\d+(st|nd|rd|th)\s+Anniversary\b.*$", "", t, flags=re.I)
    t = re.sub(r"\b(Collector.?s Edition|Limited Edition|Special Edition|Ultimate Edition|"
               r"Unrated|Repackage|Steelbook|UHD|4K|Blu-ray)\b", " ", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" :-–,")
    return t, year, is_tv


def tmdb(path, **params):
    r = requests.get(f"https://api.themoviedb.org/3/{path}",
                     params={"api_key": TMDB_KEY, **params}, timeout=30)
    r.raise_for_status()
    return r.json()


MATCH_VERSION = 5


def norm(t):
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower().replace("&", "and"))


def pick(results, q, kind):
    """Prefer a result whose title is exactly the searched title; otherwise the top result."""
    key = norm(q)
    for r in results[:10]:
        names = [r.get("title"), r.get("original_title")] if kind == "movie" else [r.get("name"), r.get("original_name")]
        if any(norm(n) == key for n in names if n):
            return r
    return results[0]


def is_anime(r):
    """Japanese animation (anime) is never added."""
    return 16 in (r.get("genre_ids") or [g.get("id") for g in r.get("genres", [])]) and (
        r.get("original_language") == "ja" or "JP" in (r.get("origin_country") or []))


def search_kinds(q, year, is_tv, kinds=None, years=None):
    for kind in (kinds or (["tv", "movie"] if is_tv else ["movie", "tv"])):
        params = {"query": q}
        if year:
            params["year" if kind == "movie" else "first_air_date_year"] = year
        res = tmdb(f"search/{kind}", **params).get("results", [])
        if not res and year:
            params.pop("year", None)
            params.pop("first_air_date_year", None)
            res = tmdb(f"search/{kind}", **params).get("results", [])
        if years and res:                    # box-set films: keep results inside the set's year range
            inside = [r for r in res if (r.get("release_date") or r.get("first_air_date") or "0")[:4].isdigit()
                      and years[0] <= int((r.get("release_date") or r.get("first_air_date"))[:4]) <= years[1]]
            res = inside or res
        if res:
            hit = pick(res, q, kind)
            imdb = tmdb(f"{kind}/{hit['id']}/external_ids").get("imdb_id")
            if imdb:
                return {"type": "movie" if kind == "movie" else "show", "imdb": imdb, "tmdb": hit["id"],
                        "matched": hit.get("title") or hit.get("name"), "v": MATCH_VERSION,
                        "year": (hit.get("release_date") or hit.get("first_air_date") or "")[:4],
                        "votes": hit.get("vote_count", 0), "anime": is_anime(hit)}
    return None


def match(raw):
    q, year, is_tv = clean(raw)
    if not q:
        return None
    found = search_kinds(q, year, is_tv)
    if not found and ":" in q:
        found = search_kinds(q.split(":")[0].strip(), year, is_tv)
    return found


SET_RE = re.compile(r"\b(\d+)[- ](?:film|movie)s?\b|\bk?collection\b|\btrilogy\b|\btriple feature\b"
                    r"|\bdouble feature\b|\b(?:I|1) ?& ?(?:II|2)\b|\bbox ?set\b", re.I)


def box_info(raw):
    """If the title looks like a box set, return (franchise name, number of films or None)."""
    t = re.sub(r"\([^)]*\)", " ", raw)
    t = re.sub(r"\b(4K|UHD|Steelbook|Limited Edition|Library Case|Collector.?s Edition)\b", " ", t, flags=re.I)
    m = SET_RE.search(t)
    if not m:
        return None
    word = m.group(0).lower()
    count = int(m.group(1)) if m.group(1) else None
    if "trilogy" in word or "triple" in word:
        count = 3
    elif "double" in word or "&" in word:
        count = 2
    base = re.sub(r"\s+", " ", SET_RE.sub(" ", t)).strip(" :-–,")
    base = re.sub(r"^(the )?(complete|essential|ultimate)\s+", "", base, flags=re.I)
    return base, count


def reader(url):
    """Fetch a page as text through the reader proxy (JoBlo and blu-ray.com block GitHub directly)."""
    for attempt in range(2):
        code, text = fetch("https://r.jina.ai/" + url, {"X-No-Cache": "true"}, timeout=90)
        if code == 200 and text:
            return text
        time.sleep(8)
    return ""


def latest_4k_date(film, set_date):
    """Newest 4K disc release of a film, from TMDB's physical release notes.
    If TMDB has no 4K note, the film's 4K debut is taken to be this box set."""
    best = None
    try:
        data = tmdb(f"movie/{film['tmdb']}/release_dates").get("results", [])
        for country in data:
            for r in country.get("release_dates", []):
                note = (r.get("note") or "").lower()
                if r.get("type") == 5 and re.search(r"4k|uhd|ultra hd", note):
                    day = (r.get("release_date") or "")[:10]
                    if day and (best is None or day > best):
                        best = day
    except Exception:
        pass
    if not best or best > set_date:
        best = set_date
    return best


def order_set(films, d):
    """Newest 4K release first (ties: newest film first)."""
    for f in films:
        if f.get("tmdb") and f.get("type") == "movie":
            f["k4"] = latest_4k_date(f, d.isoformat())
        else:
            f["k4"] = d.isoformat()
    films.sort(key=lambda f: (f["k4"], f.get("year") or ""), reverse=True)
    return films


def tmdb_collection_films(base, count, d):
    res = tmdb("search/collection", query=base).get("results", [])
    col = next((r for r in res if norm(base) and norm(base) in norm(r.get("name"))), None)
    if not col:
        return None
    parts = tmdb(f"collection/{col['id']}").get("parts", [])
    parts = [p for p in parts if p.get("release_date") and p["release_date"] <= d.isoformat()]
    parts.sort(key=lambda p: p["release_date"])
    if count:
        if len(parts) < count:
            return None
        parts = parts[:count]
    films = []
    for p in parts:
        imdb = tmdb(f"movie/{p['id']}/external_ids").get("imdb_id")
        if imdb:
            films.append({"type": "movie", "imdb": imdb, "tmdb": p["id"], "matched": p.get("title"),
                          "year": p["release_date"][:4], "anime": is_anime(p)})
    return films or None


FORMAT_WORDS = re.compile(r"^(4K|Blu-ray|4K Ultra HD|Ultra HD|DVD|Digital|Steelbook|Limited|Collector|"
                          r"Deluxe|Special|Standard|Library|Box|Criterion|\d+-Disc|\d+-Film)", re.I)


def bluray_titles(page):
    """Pull the film titles out of a blu-ray.com box-set page (two layouts are known)."""
    titles = []
    for line in page.splitlines():                       # 1) "Film A / Film B / Film C / 4K Ultra HD + Blu-ray"
        line = re.sub(r"[#*_\[\]]", "", line).strip()
        if line.count(" / ") >= 1 and "|" not in line and len(line) < 400:
            parts = [x.strip() for x in line.split(" / ")]
            parts = [x for x in parts if x and not FORMAT_WORDS.match(x)]
            if len(parts) >= 2 and all(len(x) < 80 for x in parts):
                titles = parts
                break
    if not titles:                                       # 2) "The films found in this set include: 'A', 'B' and 'C'."
        m = re.search(r"films? (?:found |included )?in this (?:set|collection) (?:include|are)[^:]*:?\s*(.+?)\.(?:\s|$)",
                      page, re.I | re.S)
        if m:
            raw = re.sub(r"\s+and\s+", ", ", m.group(1))
            titles = [x.strip(" '\"“”‘’*") for x in raw.split(",") if x.strip(" '\"“”‘’*")]
    return titles


def bluray_set_films(name):
    """Find the box set on blu-ray.com and look up every film listed in it."""
    from urllib.parse import quote
    found = reader("https://www.blu-ray.com/search/?quicksearch=1&quicksearch_country=all&section=4k"
                   "&quicksearch_keyword=" + quote(name))
    links = re.findall(r"\[([^\]]+)\]\((https?://(?:www|m)\.blu-ray\.com/movies/[^)\s]+/\d+/?)\)", found)
    key = norm(name)[:25]
    url = next((u for t, u in links if key and key in norm(t)), None)
    if not url:
        print("    blu-ray.com: set not found for", repr(name))
        return None
    page = reader(url)
    titles = bluray_titles(page)
    m = re.search(r"\|\s*(\d+)\s+Movies\s*\|", page)
    count = int(m.group(1)) if m else None
    yr = re.search(r"\|\s*(\d{4})-(\d{4})\s*\|", page)
    years = (int(yr.group(1)), int(yr.group(2))) if yr else None
    print("    blu-ray.com:", url, "| titles:", titles, "| says", count, "movies")
    if not titles or (count and len(titles) != count):
        return None
    films = []
    for t in titles:
        got = search_kinds(t, None, False, ["movie"], years)
        if not got:
            print("    blu-ray.com title not on TMDB:", repr(t))
            return None
        films.append(got)
    return films


FULL_DATE_RE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2}),? (\d{4})\b")


def date_heading(line):
    """True when a line is only a date (e.g. '### Tuesday, December 8, 2026'), not a title's details."""
    if not FULL_DATE_RE.search(line):
        return False
    rest = FULL_DATE_RE.sub("", line)
    rest = re.sub(r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday|release[sd]?|on)", "", rest, flags=re.I)
    return not re.search(r"[A-Za-z0-9]", rest)


def bluray_extras(start, cutoff):
    """Second source: 4K releases listed on blu-ray.com (newest + coming soon).
    Returns (date, tagged title) pairs; popularity is checked later."""
    out = []
    for url in BLURAY_LISTS:
        page = reader(url)
        if not page:
            print("  blu-ray.com list unavailable:", url)
            continue
        lines = page.splitlines()
        n, heading = 0, None
        link_re = re.compile(r"\[([^\]!]+?)\]\(https?://(?:www|m)\.blu-ray\.com/movies/[^)\s]*4K-Blu-ray/\d+/?\)")
        for i, line in enumerate(lines):
            m = link_re.search(line)
            if not m:
                fd = FULL_DATE_RE.search(line)             # a date on its own line = heading for titles below
                if date_heading(line):
                    heading = dt.date(int(fd.group(3)), MONTHS[fd.group(1)[:3].lower()], int(fd.group(2)))
                continue
            title = re.sub(r"\s*4K\b.*$", "", m.group(1).strip(), flags=re.I).strip()
            when = None
            for nxt in [line[m.end():]] + lines[i + 1:i + 6]:   # a date right after the title
                if link_re.search(nxt) or date_heading(nxt):
                    break                                  # next title or next date heading: no date of its own
                fd = FULL_DATE_RE.search(nxt)
                if fd:
                    when = dt.date(int(fd.group(3)), MONTHS[fd.group(1)[:3].lower()], int(fd.group(2)))
                    break
            when = when or heading
            if title and when and start <= when <= cutoff:
                out.append((when, EXTRA_TAG + title))
                n += 1
        print(f"  blu-ray.com list: {n} dated 4K titles in range")
        if n == 0:                                         # show what the page looked like
            links = [l.strip()[:140] for l in lines if "blu-ray.com/movies/" in l]
            dates = [l.strip()[:80] for l in lines if FULL_DATE_RE.search(l)]
            print(f"    (page length {len(page)}, {len(links)} film links, {len(dates)} date lines)")
            for l in (links[:4] + dates[:4]):
                print("    |", l)
    return dedupe(out)


ORD_DAY_RE = re.compile(r"^(\d{1,2})(st|nd|rd|th)$")
# Anything that means "no exact day yet": these releases are never added.
UNSURE_RE = re.compile(r"^(estimated|anticipated|expected|tba|tbc|tbd|coming soon|this (year|month|quarter)"
                       r"|next (year|month|quarter)|q[1-4]|\d{4}|(q[1-4]|h[12]|early|mid|late)\b.*\d{4}"
                       r"|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{4})\b", re.I)


def releases_page(url):
    lines = [re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", l).strip(" #*-\t") for l in reader(url).splitlines()]
    return [l for l in lines if l]


def releases_parse(lines, y, m):
    """Each release is: title / '4K Blu-ray' / score / then either its day ('15th') or an
    unsure marker ('2026', 'Q4', 'Estimated'). The calendar layout instead puts a day heading
    (written twice, '3rd 3rd') above that day's releases. Only releases with an exact day count."""
    out, day = [], None
    for i, line in enumerate(lines):
        low = line.lower()
        if ORD_DAY_RE.match(line) and i + 1 < len(lines) and lines[i + 1] == line:
            day = int(ORD_DAY_RE.match(line).group(1))       # calendar day heading
            continue
        if UNSURE_RE.match(line) and not (i + 1 < len(lines) and lines[i + 1].lower() == "4k blu-ray"):
            if not (i >= 1 and lines[i - 1].isdigit()):      # a section like "Estimated Q4": no exact day below
                day = None
            continue
        if low == "4k blu-ray" or line.isdigit() or i + 1 >= len(lines) or lines[i + 1].lower() != "4k blu-ray":
            continue
        j = i + 2                                            # skip the score after "4K Blu-ray"
        while j < len(lines) and lines[j].isdigit():
            j += 1
        after = lines[j] if j < len(lines) else ""
        nxt = lines[j + 1] if j + 1 < len(lines) else ""
        if after.lower().startswith(("released", "out now")) or after.endswith("ago"):
            after = nxt
        heading = nxt == after                               # doubled line = next section's heading
        when_day = None
        if ORD_DAY_RE.match(after) and not heading:          # day written right after this release
            when_day = int(ORD_DAY_RE.match(after).group(1))
        elif UNSURE_RE.match(after) and not heading:         # '2026' / 'Q4' / 'Estimated': no exact day
            continue
        elif day:                                            # under a calendar day heading
            when_day = day
        if not when_day:
            continue
        try:
            out.append((dt.date(y, m, when_day), line))
        except ValueError:
            pass
    return out


def releases_extras(start, cutoff):
    """Third source: releases.com 4K Blu-ray (TV series + movies), one month at a time.
    Releases with no exact day yet (TBA, 'Estimated', just a year or quarter) are left out."""
    out = []
    y, m = start.year, start.month
    while (y, m) <= (cutoff.year, cutoff.month):
        mon = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"][m - 1]
        got = []
        for kind in ("calendar", "hot"):
            lines = releases_page(f"https://www.releases.com/{kind}/tv-series_movies_4k-blu-ray/{y}-{mon}")
            items = [(d, t) for d, t in releases_parse(lines, y, m) if start <= d <= cutoff]
            print(f"  releases.com {kind} {y}-{mon}: {len(items)} titles with an exact day")
            if not items and lines:
                print("    sample:", " | ".join(lines[:14])[:300])
            got += items
            time.sleep(1)
        out += [(d, RELEASES_TAG + t) for d, t in got]
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return dedupe(out)


HDD_DAY_RE = re.compile(r"^(January|February|March|April|May|June|July|August|September|October|November|December)"
                        r" (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})$", re.I)


def hdd_extras(start, cutoff):
    """Fourth source: High-Def Digest 4K release dates. A heading like 'December 8th, 2026'
    is followed by that day's releases ('Jerry Maguire - 30th Anniversary 4K Ultra HD Blu-ray')."""
    out, day = [], None
    lines = [re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", l).strip(" #*-\t") for l in reader(HDD_URL).splitlines()]
    for line in lines:
        if not line or line.startswith("!"):
            continue
        h = HDD_DAY_RE.match(line.rstrip(":"))
        if h:
            day = dt.date(int(h.group(3)), MONTHS[h.group(1)[:3].lower()], int(h.group(2)))
            continue
        if day and re.search(r"4K Ultra HD", line, re.I) and len(line) < 150:
            title = re.split(r"\s+-\s+|\s+4K Ultra HD", line)[0].strip()
            if title and start <= day <= cutoff:
                out.append((day, HDD_TAG + title))
        elif day and len(line) > 150:                      # long text = end of the date list
            day = None
    print(f"  highdefdigest: {len(out)} dated 4K titles in range")
    return dedupe(out)


def tmdb_extras(start, cutoff):
    """Fifth source: popular films whose TMDB release dates include a physical 4K/UHD
    release with an exact day inside the window."""
    out = []
    page, pages = 1, 1
    while page <= min(pages, 10):
        data = tmdb("discover/movie", with_release_type=5, sort_by="popularity.desc", page=page,
                    **{"release_date.gte": start.isoformat(), "release_date.lte": cutoff.isoformat(),
                       "vote_count.gte": EXTRA_MIN_VOTES})
        pages = data.get("total_pages", 1)
        for r in data.get("results", []):
            try:
                rel = tmdb(f"movie/{r['id']}/release_dates").get("results", [])
            except Exception:
                continue
            for country in rel:
                for x in country.get("release_dates", []):
                    day = (x.get("release_date") or "")[:10]
                    if x.get("type") == 5 and re.search(r"4k|uhd|ultra hd", (x.get("note") or "").lower()) \
                            and day and start.isoformat() <= day <= cutoff.isoformat():
                        y = (r.get("release_date") or "")[:4]
                        out.append((dt.date.fromisoformat(day), TMDB_TAG + f"{r['title']} ({y})"))
        page += 1
    out.sort(key=lambda x: x[0], reverse=True)              # newest 4K date per film wins
    print(f"  tmdb: {len(out)} 4K disc releases in range")
    return dedupe(out)


def is_extra(raw):
    return any(raw.startswith(t) for t in EXTRA_TAGS)


def extra_title(raw):
    return raw.split("] ", 1)[1]


def auto_set(raw, d):
    """Work out a box set's films: TMDB collection first, then the set's blu-ray.com page."""
    info = box_info(raw)
    if not info or not info[0]:
        return None
    base, count = info
    films = tmdb_collection_films(base, count, d)
    source = "TMDB collection"
    if not films:
        films = bluray_set_films(re.sub(r"\([^)]*\)", " ", raw).replace("4K", " ").strip())
        source = "blu-ray.com"
    if not films:
        return None
    films = order_set(films, d)
    return {"films": films, "v": MATCH_VERSION,
            "matched": f"(box set from {source}) " + " / ".join(f["matched"] for f in films)}


def from_override(o):
    """An override can be {"skip": true}, {"imdb": "tt..", "type": "movie"},
    {"search": "Corrected Title", "year": 1988, "type": "movie"},
    or a box set: {"films": [{"search": "Title", "year": 1984}, ...]}."""
    if o.get("skip"):
        return "skip"
    if o.get("films"):
        got = []
        for f in o["films"]:
            if isinstance(f, str):
                f = {"search": f}
            one = from_override({"type": "movie", **f})
            if isinstance(one, dict):
                one["matched"] = one["matched"].replace("(fix) ", "")
                got.append(one)
            else:
                print("    set film not found:", f)
        if not got:
            return None
        return {"films": got, "matched": "(box set)"}
    if o.get("imdb"):
        return {"type": o.get("type", "movie"), "imdb": o["imdb"], "matched": "(fix)"}
    if o.get("search"):
        kinds = None
        if o.get("type") == "movie":
            kinds = ["movie"]
        elif o.get("type") == "show":
            kinds = ["tv"]
        found = search_kinds(o["search"], o.get("year"), o.get("type") == "show", kinds)
        if found:
            found["matched"] = "(fix) " + found["matched"]
        return found
    return None


def find_list_id():
    r = requests.get(f"{MDB}/lists/user", params={"apikey": MDB_KEY}, timeout=30)
    print("MDBList lists lookup:", r.status_code)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict):
        data = data.get("lists") or data.get("data") or []
    for l in data:
        if l.get("name") == LIST_NAME:
            return l["id"]
    names = [l.get("name") for l in data]
    sys.exit(f"List {LIST_NAME!r} not found. Create a STATIC list with that exact name on mdblist.com. Your lists: {names}")


def mdb_items_call(list_id, action, entries):
    body = {"movies": [{"imdb": e["imdb"]} for e in entries if e["type"] == "movie"],
            "shows": [{"imdb": e["imdb"]} for e in entries if e["type"] == "show"]}
    r = requests.post(f"{MDB}/lists/{list_id}/items/{action}", params={"apikey": MDB_KEY},
                      json=body, timeout=60)
    print(f"   MDBList {action}:", r.status_code, r.text[:120])
    return r.status_code in (200, 201)


def main():
    today = dt.date.today()
    cutoff = today + dt.timedelta(days=LOOKAHEAD_DAYS - 1)   # 10-day window incl. today
    print("Today:", today, "| showing releases up to:", cutoff)

    cache = load(CACHE_FILE, {})
    overrides = {**FIXES, **load(OVERRIDE_FILE, {})}
    found, total = [], 0
    for year, month, url in month_urls(cutoff):
        print(url)
        items = scrape_month(year, url)
        if not items:
            prefix = f"{year}-{month:02d}"
            old = [(dt.date.fromisoformat(v["date"]), k) for k, v in cache.items()
                   if k != SYNCED and isinstance(v, dict) and str(v.get("date", "")).startswith(prefix)]
            old.sort(key=lambda x: x[0])
            if old:
                print("  0 titles this time - keeping", len(old), "items already saved for this month")
                items = old
        total += len(items)
        print("  ->", len(items), "titles | running total:", total)
        found += items
        time.sleep(1)
    if total == 0:
        sys.exit("Found 0 releases - JoBlo and the proxy both failed. Send this log to Claude.")

    y0, m0 = map(int, START.split("-"))
    print("Checking blu-ray.com for popular 4K releases JoBlo missed...")
    found += bluray_extras(dt.date(y0, m0, 1), cutoff)
    print("Checking releases.com for popular 4K releases both missed...")
    found += releases_extras(dt.date(y0, m0, 1), cutoff)
    print("Checking High-Def Digest and TMDB for any popular 4K releases still missing...")
    for name, fn in (("highdefdigest", hdd_extras), ("tmdb", tmdb_extras)):
        try:
            found += fn(dt.date(y0, m0, 1), cutoff)
        except Exception as e:
            print(f"  {name} failed:", e)
    found += [(dt.date.fromisoformat(d), t) for d, t in MANUAL_ADDS]

    found = [(d, t) for d, t in found if d <= cutoff]
    found.sort(key=lambda x: -x[0].toordinal())          # NEWEST FIRST (stable within a day)
    print(len(found), "releases dated up to", cutoff)

    desired, seen, done, held = [], set(), set(), []
    for d, raw in found:
        if raw in done:            # JoBlo listed this title twice: keep the newest date
            continue
        done.add(raw)
        entry = None
        try:
            if raw in overrides:
                sig = json.dumps(overrides[raw], sort_keys=True)
                old = cache.get(raw)
                if isinstance(old, dict) and old.get("ov") == sig:
                    entry = old                      # override already looked up before
                else:
                    entry = from_override(overrides[raw])
                    if isinstance(entry, dict) and entry.get("films"):
                        entry["films"] = order_set(entry["films"], d)
                        entry["matched"] = "(box set) " + " / ".join(f["matched"] for f in entry["films"])
                    if entry == "skip":
                        print("  skipped (fix):", repr(raw))
                        continue
                    if not entry:
                        print("  FIX FAILED:", repr(raw), "- check FIXES")
                        continue
                    entry["ov"] = sig
                    print("  fixed:", repr(raw), "->", entry["matched"], entry.get("imdb", ""))
            else:
                entry = cache.get(raw)
                if is_extra(raw):                    # blu-ray.com / releases.com title: must be popular, no box sets
                    if not isinstance(entry, dict) or entry.get("v") != MATCH_VERSION:
                        title = extra_title(raw)
                        entry = None if box_info(title) else match(title)
                        if not entry:
                            entry = {"v": MATCH_VERSION, "unused": "no match or box set"}
                        elif entry.get("votes", 0) < EXTRA_MIN_VOTES:
                            entry = {"v": MATCH_VERSION, "unused": f"not popular ({entry.get('votes', 0)} votes)"}
                        else:
                            print("  extra from", raw.split("]")[0][1:] + ":", repr(title), "->", entry["matched"], entry["imdb"])
                        cache[raw] = entry
                    if entry.get("unused"):
                        continue
                elif not isinstance(entry, dict) or entry.get("v") != MATCH_VERSION:
                    if box_info(raw):                # a box set: never match it to a single film
                        entry = auto_set(raw, d)
                        if not entry:
                            print("  BOX SET needs adding to FIXES:", repr(raw))
                            continue
                        print("  box set:", repr(raw), "->", entry["matched"])
                    else:
                        entry = match(raw)
                        if not entry:
                            print("  UNMATCHED:", repr(raw), "(add it to FIXES)")
                            continue
                        print("  matched:", repr(raw), "->", entry["matched"], entry["imdb"])
        except Exception as e:
            print("  TMDB error for", repr(raw), e)
            continue
        entry["date"] = d.isoformat()
        cache[raw] = entry
        if is_extra(raw):                              # decide after all JoBlo titles are known
            held.append((raw, entry))
            continue
        films = entry.get("films") or [entry]          # a box set adds every film in it
        for f in films:
            if f.get("anime"):
                print("  skipped anime:", f.get("matched"))
                continue
            if f["imdb"] not in seen:
                seen.add(f["imdb"])
                title = raw if len(films) == 1 else f"{raw} -> {f['matched']}"
                desired.append({"type": f["type"], "imdb": f["imdb"], "title": title, "date": entry["date"]})
    held.sort(key=lambda h: next(i for i, t in enumerate(EXTRA_TAGS) if h[0].startswith(t)))   # source priority
    for raw, entry in held:                            # extras that JoBlo (or blu-ray.com) doesn't have
        if entry.get("anime"):
            print("  skipped anime:", entry.get("matched"))
        elif entry["imdb"] in seen:
            print("  already listed, ignoring copy from", raw.split("]")[0][1:] + ":", extra_title(raw))
        else:
            seen.add(entry["imdb"])
            desired.append({"type": entry["type"], "imdb": entry["imdb"], "title": raw, "date": entry["date"]})
    desired.sort(key=lambda e: e["date"], reverse=True)  # newest first; box-set order kept within a day
    save(cache)

    keys = lambda L: [(e["type"], e["imdb"]) for e in L]
    synced = cache.get(SYNCED, [])
    if keys(desired) == keys(synced):
        print("List is already up to date. Nothing to change.")
        print("DONE")
        return

    list_id = find_list_id()
    if synced:
        print("Clearing", len(synced), "old items so the order can be rebuilt...")
        for i in range(0, len(synced), 100):
            if not mdb_items_call(list_id, "remove", synced[i:i + 100]):
                sys.exit("Could not clear the old items - see the MDBList remove line above.")
            time.sleep(1)
        cache[SYNCED] = []
        save(cache)

    print("Adding", len(desired), "items, newest first...")
    added = []
    for e in desired:
        print(" ", e["date"], e["title"])
        if not mdb_items_call(list_id, "add", [e]):
            cache[SYNCED] = added
            save(cache)
            sys.exit("MDBList add failed - see the MDBList add line above. Next run will retry.")
        added.append({"type": e["type"], "imdb": e["imdb"]})
        cache[SYNCED] = added
        save(cache)
        time.sleep(ADD_DELAY)
    print("DONE")


if __name__ == "__main__":
    main()
