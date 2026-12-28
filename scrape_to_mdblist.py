"""JoBlo 4K Blu-ray pages -> TMDB match -> MDBList static lists (4K and regular Blu-ray).
Covers the last MONTHS_BACK months (rolling, default 12) up to LOOKAHEAD_DAYS days ahead of today. When anything changes,
the list is cleared and re-added newest -> oldest so the order is stored in the list itself."""
import os, re, io, gzip, json, sys, time, html, copy, threading, contextlib, datetime as dt
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from urllib.parse import quote
import requests
from bs4 import BeautifulSoup

TMDB_KEY = os.environ["TMDB_API_KEY"]
MDB_KEY = os.environ["MDBLIST_API_KEY"]
LIST_NAME = os.environ.get("MDBLIST_LIST_NAME", "Latest 4K Blu-ray Releases")
# The list covers a rolling window: this month and the MONTHS_BACK-1 months before it, so it never
# needs changing for a new year. Set START_MONTH (e.g. "2026-01") only to force a fixed start.
MONTHS_BACK = max(1, int(os.environ.get("MONTHS_BACK", "12")))
START = os.environ.get("START_MONTH", "")
LOOKAHEAD_DAYS = int(os.environ.get("LOOKAHEAD_DAYS") or "2")   # today + tomorrow: a disc goes in the day before (owner, 9 Dec: 7 was too early)
ADD_DELAY = float(os.environ.get("ADD_DELAY", "1.1"))
# How many titles go into ONE MDBList call. Each call counts once against your daily
# API limit however many titles it carries, so big batches save a lot of the limit.
# Set to 1 to go back to one title per call.
ADD_BATCH = max(1, int(os.environ.get("ADD_BATCH", "100")))
MAX_SHRINK = float(os.environ.get("MAX_SHRINK", "0.5"))   # a list may not lose more than this share in one run
MAX_TMDB_ERRORS = int(os.environ.get("MAX_TMDB_ERRORS", "10"))   # more failed lookups than this: don't touch the list
EXTRA_MIN_VOTES = int(os.environ.get("EXTRA_MIN_VOTES", "1000"))   # an older 4K title, any source (less VOTE_GRACE)
NEW_4K_MIN_VOTES = int(os.environ.get("NEW_4K_MIN_VOTES", "300"))   # a new 4K film: made the year of its release or the year before (new films are
                                                                    # still collecting votes)
ENGLISH_ONLY = os.environ.get("ENGLISH_ONLY", "1") != "0"           # every title must be English-language (not manual adds)
BLURAY_TAG = "[blu-ray.com] "   # backup source 1: blu-ray.com release calendar (US)
HDREPORT_TAG = "[hd-report] "   # backup source 2: HD Report 4K release dates
HDREPORT_URL = "https://hd-report.com/?p=89423"
BD_TAG = "[blu-ray.com BD] "   # backup source 3: regular (non-4K) Blu-rays from the same calendar
RELEASES_TAG = "[releases.com] "   # backup source 4: releases.com 4K calendar (TV series and movies)
PMN_TAG = "[physicalmedia] "   # main backup source: physicalmedia.news upcoming releases (4K entries)
PMN_BD_TAG = "[physicalmedia BD] "   # ...and its regular (non-4K) Blu-rays
BD_TAGS = (PMN_BD_TAG, BD_TAG)   # regular Blu-ray sources (the "no 4K" list)
# priority order when sources disagree; JoBlo always comes first
EXTRA_TAGS = [PMN_TAG, BLURAY_TAG, RELEASES_TAG, HDREPORT_TAG, PMN_BD_TAG, BD_TAG]
PMN_SEEN = "__physicalmedia_seen__"   # physicalmedia.news only lists upcoming releases: remember what it listed
JOBLO_MONTHS = "__joblo_months__"     # each JoBlo month's own listings, for a day that month can't be read
PAST_SEEN = "__past_releases_seen__"  # other backups: releases already out, so a half-loaded page can't drop them
# Regular Blu-rays are only added when the title has NO 4K release, and only for very popular
# TV shows and very popular new movies (so old catalog reissues stay out).
BD_SHOW_MIN_VOTES = int(os.environ.get("BD_SHOW_MIN_VOTES", "1000"))
BD_MOVIE_MIN_VOTES = int(os.environ.get("BD_MOVIE_MIN_VOTES", "300"))
BD_OLD_MOVIE_MIN_VOTES = int(os.environ.get("BD_OLD_MOVIE_MIN_VOTES", "1000"))   # ...an older movie (before last year)
VOTE_GRACE = int(os.environ.get("VOTE_GRACE", "400"))   # the 1000-vote bars let in titles this close to them (600+)
THIS_YEAR = [dt.date.today().year]                                  # set by main() (tests can change "today")

# Regular Blu-rays (no 4K) go into their own list. Create a STATIC list with this name to use it.
BD_LIST_NAME = os.environ.get("MDBLIST_BD_LIST_NAME", "Latest Blu-ray Releases (No 4K)")
ARCHIVE_LIST_NAME = os.environ.get("MDBLIST_ARCHIVE_LIST_NAME", "All 4K Blu-ray Releases (2016-)")   # optional
MDB_MISSING = "__mdb_missing__"                                    # titles MDBList answered "not_found" for
MDB_SUSPECT = "__mdb_suspect__"                                    # titles sent in an add that had a "not_found"
_MISSING_AGED = []
POPULAR_ORDER = "__popular_order__"   # lists already put in popularity order within each day
MDB_BY_TMDB = "__mdb_by_tmdb__"   # "show:tt..." -> TMDB id: titles MDBList has with no IMDb id, sent by TMDB id
BY_TMDB = {}
MDB_MISSING_DAYS = int(os.environ.get("MDB_MISSING_DAYS", "30"))   # ...looked up every run; re-added anyway after this
LIST_CHECK_DAYS = int(os.environ.get("LIST_CHECK_DAYS", "7"))   # look at the real lists this often

CACHE_FILE, OVERRIDE_FILE = "cache.json", "overrides.json"
FIXES_FILE = os.environ.get("FIXES_FILE", "fixes.json")   # your title fixes and manual additions
FIXES_BACKUP = "__fixes_backup__"
SYNCED = "__synced__"
SYNCED_BD = "__synced_bd__"
SYNCED_ARCHIVE = "__synced_archive__"
ARCHIVE_EVER = "__archive_ever__"
HIST4K = "__4k_history__"
BD_HIST = "__bd_history__"           # every title the Blu-ray list has held: it stays until the title comes out on 4K
BD_KEEP = os.environ.get("BD_KEEP", "1") != "0"   # 1: the Blu-ray list keeps titles past 12 months, until a 4K comes out
JOBLO_DOWN = "__joblo_down_since__"   # first day of the current run of days JoBlo gave nothing at all
SOURCE_ZERO = "__source_zero__"       # backup source -> runs in a row it gave nothing
JOBLO_ALERT_DAYS = int(os.environ.get("JOBLO_ALERT_DAYS", "14"))   # alert only when JoBlo is unreadable this long
SOURCE_ALERT_RUNS = int(os.environ.get("SOURCE_ALERT_RUNS", "3"))  # alert when a backup gives nothing this many runs
FIRST_4K_ONLY = os.environ.get("FIRST_4K_ONLY", "1") == "1"   # Latest 4K: first-time 4K releases only, no re-issues
NEW_EDITIONS = os.environ.get("NEW_EDITIONS", "0") != "0"   # 1: also list a plain new 4K release of a film already on 4K (off: only real upgrades, as manual adds)
PACKAGING_RE = re.compile(r"steel ?book|anniversary|limited|repackage|collector|edition|slip ?cover|mondo", re.I)
PACKAGED_KEY = "__packaged__"   # PACKAGED, saved: a day blu-ray.com is down still knows its Steelbooks
PACKAGED = set()   # (date, title) of releases whose source name said Steelbook / edition before it was shortened
REISSUE_GRACE_DAYS = int(os.environ.get("REISSUE_GRACE_DAYS", "60"))   # sources' dates may differ by this much
DV_UPGRADES = os.environ.get("DV_UPGRADES", "1") != "0"   # 1: a re-release that adds Dolby Vision is listed
RESTORATION_UPGRADES = os.environ.get("RESTORATION_UPGRADES", "1") != "0"   # 1: a re-release on a NEW 4K restoration is listed
RESTORED_KEY = "__new_restoration__"   # "film key|release date" -> [true/false, the article's words, its link]
DV_WAIT_DAYS = int(os.environ.get("DV_WAIT_DAYS", "7"))   # a Dolby Vision re-release goes in this long after it's out
DV_MAX_PAGES = int(os.environ.get("DV_MAX_PAGES", "300"))   # blu-ray.com disc pages read per run at most
DISCS_KEY = "__4k_discs__"   # film key -> blu-ray.com 4K discs of it, "date|id|keywords"
DISCS = {}
DV_KEY = "__dolby_vision__"   # blu-ray.com disc id -> true / false (has Dolby Vision), once its specs are posted
VERIFIED = "__verified__"
REPORT = {"attention": [], "notes": []}   # shown on the run's summary page
LAST_RUN = "__last_run__"   # changes every run, so every run commits and GitHub keeps the schedule on
LAST_VOD_RUN = "__last_vod_run__"   # the VOD-only run's: its backup time skips if it (or a full run) ran in the last 4 h
MDB = "https://api.mdblist.com"
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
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
    """Written to a temporary file first, then swapped in: a run stopped mid-write (timeout, cancel) can never
    leave a half-written cache.json behind for the next run."""
    tmp = CACHE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cache, f, indent=2, ensure_ascii=False)
    os.replace(tmp, CACHE_FILE)


def start_date(today):
    """First day of the oldest month in the window."""
    if START:
        y, m = map(int, START.split("-"))
        return dt.date(y, m, 1)
    n = today.year * 12 + today.month - 1 - (MONTHS_BACK - 1)
    return dt.date(n // 12, n % 12 + 1, 1)


def each_month(start, last):
    """(year, month) for every month from start's to last's, both included."""
    y, m = start.year, start.month
    while (y, m) <= (last.year, last.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


FULL_READ_DAYS = int(os.environ.get("FULL_READ_DAYS", "7"))       # every month re-read this often
RECENT_READ_DAYS = int(os.environ.get("RECENT_READ_DAYS", "21"))  # other nights: from this many days back
LAST_FULL_READ = "__last_full_read__"


def month_urls(start, cutoff):
    for y, m in each_month(start, cutoff):
        yield y, m, f"https://www.joblo.com/new-movies/{y}/{m:02d}/4k-blu-ray/date/"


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


def parse_html(page, year):
    soup = BeautifulSoup(page, "html.parser")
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
    """Reads one month of JoBlo. JoBlo refuses GitHub's servers directly (403), so after one quick direct
    try it is read through the reader service, which is the only way that has ever worked. JoBlo lets some
    requests through and blocks others, so a refused page gets one more try a little later; after that
    the backup sources cover the month."""
    code, text = fetch(url, BROWSER, timeout=20)
    if code == 200:
        items = parse_html(text, year) or parse_markdown(text, year)
        if items:
            print(f"  direct: {len(items)} titles")
            return items
    print(f"  direct: status {code}")
    last_text = ""
    for attempt in range(2):
        if attempt:
            time.sleep(20)
        code, text = fetch("https://r.jina.ai/" + url, {"X-No-Cache": "true"})
        if code != 200:
            print(f"  reader: status {code}")
            continue
        items = parse_markdown(text, year) or parse_html(text, year)
        if items:
            print(f"  reader: {len(items)} titles")
            return items
        print(f"  reader: page read but 0 titles (length {len(text)}) - JoBlo's security check")
        last_text = text if len(text) > len(last_text) else last_text
    if last_text:
        debug_sample(last_text)
    return []


def clean(raw, split=True):
    year = None
    m = re.search(r"\((\d{4})\)", raw)
    if m:
        year = int(m.group(1))
    t = re.sub(r"\([^)]*\)", " ", raw)
    num = r"(?:\d+|One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten)"
    is_tv = bool(re.search(r"complete (series|(\w+ )?season)|\bseasons?\s+" + num + r"\b|tv series"
                           r"|:\s*series\s+" + num + r"\b|\S\s*[:\-–]\s*(the )?final season\b", t, re.I))   # UK 'Series 25', 'The Final Season'
    t = re.sub(r"[:\-–]?\s*(The )?Complete (Series|(\w+ )?Season).*$", "", t, flags=re.I)
    t = re.sub(r"\s*[:\-–,]?\s*Seasons?\s+" + num + r"(?:\s*(?:-|&|and|to)\s*" + num + r")?\b.*$", "", t, flags=re.I)
    t = re.sub(r"\s*:\s*Series\s+" + num + r"\b.*$|(?<=\S)\s*[:\-–]\s*(The )?Final Season\b.*$", "", t, flags=re.I)
    if split and " - " in t:
        t = t.split(" - ")[0]
    t = re.sub(r"\b\d+(st|nd|rd|th)\s+Anniversary\b.*$", "", t, flags=re.I)
    t = re.sub(r"\b(Collector.?s Edition|Limited Edition|Special Edition|Ultimate Edition|"
               r"Unrated|Repackage|Steelbook|UHD|4K|Blu-ray)\b", " ", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" :-–,")
    return t, year, is_tv


TMDB_WORKERS = int(os.environ.get("TMDB_WORKERS", "8"))   # TMDB lookups done at the same time (1 = one by one)
_TMDB_MEMO, _TMDB_LOCK = {}, threading.Lock()


def tmdb(path, **params):
    """TMDB lookup. Each answer is remembered for the rest of the run, so asking twice costs nothing."""
    key = (path, tuple(sorted(params.items())))
    with _TMDB_LOCK:
        if key in _TMDB_MEMO:
            return copy.deepcopy(_TMDB_MEMO[key])
    data = tmdb_fetch(path, **params)
    with _TMDB_LOCK:
        _TMDB_MEMO[key] = data
    return copy.deepcopy(data)


def tmdb_fetch(path, **params):
    """TMDB lookup. Waits and retries if TMDB is busy (429) or has a hiccup, instead of losing the title."""
    for attempt in range(4):
        try:
            r = requests.get(f"https://api.themoviedb.org/3/{path}",
                             params={"api_key": TMDB_KEY, **params}, timeout=30)
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(3 + attempt * 5)
            continue
        if (r.status_code == 429 or r.status_code >= 500) and attempt < 3:
            time.sleep(3 + attempt * 5)
            continue
        r.raise_for_status()
        return r.json()


MATCH_VERSION = 14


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


ARCHIVE_PASS = [False]                                # True while the all-time list's older titles are checked
YEAR_SLACK = int(os.environ.get("YEAR_SLACK", "2"))   # a known film year may be off by this much, no more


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
        if res and year and (kind == "movie" or not is_tv):   # a film's year also rules out far-off TV shows
            # TMDB's year search also matches re-releases: 'Frankenstein (1981)' found Young Frankenstein (1974)
            # through a 1981 re-release. Keep only films made within a couple of years of the stated year.
            def near(r):
                w = (r.get("release_date") or r.get("first_air_date") or "")[:4]
                return w.isdigit() and abs(int(w) - year) <= YEAR_SLACK
            res = [r for r in res if near(r)]
            if not res and ("year" in params or "first_air_date_year" in params):
                params.pop("year", None)
                params.pop("first_air_date_year", None)
                res = [r for r in tmdb(f"search/{kind}", **params).get("results", []) if near(r)]
        if res:
            found = tmdb_entry(pick(res, q, kind), kind)
            if found:
                return found
    return None


def tmdb_entry(hit, kind):
    """A TMDB search result as a saved match, or None if TMDB has no IMDb id for it."""
    imdb = tmdb(f"{kind}/{hit['id']}/external_ids").get("imdb_id")
    if not imdb:
        return None
    return {"type": "movie" if kind == "movie" else "show", "imdb": imdb, "tmdb": hit["id"],
            "matched": hit.get("title") or hit.get("name"), "v": MATCH_VERSION,
            "year": (hit.get("release_date") or hit.get("first_air_date") or "")[:4],
            "votes": hit.get("vote_count", 0), "anime": is_anime(hit), "lang": hit.get("original_language")}


def match(raw):
    q, year, is_tv = clean(raw)
    if not q:
        return None
    if is_tv:
        year = None                  # a season's year isn't the show's: 'Fallout: Season Two (2025)' is the 2024 show
    found = None
    full = clean(raw, split=False)[0]
    if full != q:                    # 'Mission: Impossible - Fallout' is a title, not 'Mission: Impossible' + extras
        found = search_kinds(full, year, is_tv)
    found = found or search_kinds(q, year, is_tv)
    if not found and re.search(r"\s3-?D$", q, re.I):       # a 3D edition: 'The LEGO Movie 3D' (but 'Step Up 3D' is a title,
        q = re.sub(r"\s3-?D$", "", q, flags=re.I)          # so the full name is always tried first)
        found = search_kinds(q, year, is_tv)
    if not found and ":" in q:
        found = search_kinds(q.split(":")[0].strip(), year, is_tv)
    if not found:
        found = fuzzy_match(q, year, is_tv)
        if found:
            print("  TYPO FIXED:", repr(raw), "->", found["matched"], found["year"], found["imdb"])
            REPORT["notes"].append(f"Typo fixed automatically: **{raw}** → {found['matched']} ({found['year']}). "
                                   "If that's wrong, add the title to fixes.json.")
    return found


FUZZY_MIN = float(os.environ.get("FUZZY_MIN", "0.85"))


def numbers(title):
    """Sequel numbers in a title: '2', 'II', 'Part 3' -> {'2'} / {'3'}."""
    roman = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}
    out = set()
    for w in re.findall(r"[a-z0-9]+", title.lower()):
        if w.isdigit():
            out.add(str(int(w)))
        elif w in roman:
            out.add(roman[w])
    return out


def typo_of(q, name):
    """True if `name` is `q` with a small slip: the same apart from at most 2 letters ('Raider' -> 'Rider',
    'Memoris' -> 'Memoirs', 'Southpark' -> 'South Park'), or with one word more or less ('Faces of Death Part III',
    'The Sugar Cookies'). A different real word is not a slip: 'Consenting Adultery' is not 'Consenting Adults'."""
    a, b = norm(q), norm(name)
    if a == b:
        return True
    wa = [w for w in (norm(x) for x in q.split()) if w]
    wb = [w for w in (norm(x) for x in name.split()) if w]
    for x, y in ((wa, wb), (wb, wa)):
        if len(x) == len(y) + 1 and any(x[:i] + x[i + 1:] == y for i in range(len(x))):
            return True
    changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b).get_opcodes()
                  if tag != "equal")
    return changed <= 2


def fuzzy_match(q, year, is_tv):
    """For a misspelt title: search again leaving out one word at a time, then accept a result only if
    its title is the searched one with a small slip (typo_of) and, if a year is known, from within a year of it."""
    words = q.split()
    variants = [" ".join(words[:i] + words[i + 1:]) for i, w in enumerate(words) if len(w) >= 3 and len(words) > 1]
    variants = [v for v in variants if len(norm(v)) >= 4][:5]
    kind = "tv" if is_tv else "movie"
    best, best_score = None, 0
    for v in variants:
        for r in tmdb(f"search/{kind}", query=v).get("results", [])[:10]:
            when = (r.get("release_date") or r.get("first_air_date") or "")[:4]
            if year and (not when.isdigit() or abs(int(when) - year) > 1):
                continue
            names = [n for n in (r.get("title"), r.get("original_title"), r.get("name"), r.get("original_name")) if n]
            names = [n for n in names if numbers(n) == numbers(q) and typo_of(q, n)]   # never swap a sequel or a word
            score = max((SequenceMatcher(None, norm(q), norm(n)).ratio() for n in names), default=0)
            if score > best_score:
                best, best_score = r, score
    if not best or best_score < FUZZY_MIN:
        return None
    found = tmdb_entry(best, kind)
    if found:
        found["fuzzy"] = True
    return found


SET_RE = re.compile(r"\b(\d+)[- ](?:film|movie)s?\b|\bk?collection\b|\btrilogy\b|\btriple feature\b"
                    r"|\bdouble feature\b|\b(?:I|1) ?& ?(?:II|2)\b|\bbox ?set\b|\btetralogy\b|\bquadrilogy\b|\bcomplete legacy\b|\banthology\b(?!\s+[a-z])", re.I)


def slash_parts(raw):
    """'Gremlins / Gremlins 2: The New Batch (1984)' -> ['Gremlins', 'Gremlins 2: The New Batch'] (several films on one disc)."""
    t = re.sub(r"\([^)]*\)", " ", raw)
    t = re.sub(r"\b(4K|UHD|Steelbook|Limited Edition|Library Case|Collector.?s Edition)\b", " ", t, flags=re.I)
    parts = [re.sub(r"\s+", " ", x).strip(" :-–,") for x in t.split(" / ")]
    parts = [x for x in parts if x]
    return parts if len(parts) >= 2 else None


def box_info(raw):
    """If the title looks like a box set, return (franchise name, number of films or None)."""
    t = re.sub(r"\([^)]*\)", " ", raw)
    t = re.sub(r"\b(4K|UHD|Steelbook|Limited Edition|Library Case|Collector.?s Edition)\b", " ", t, flags=re.I)
    m = SET_RE.search(t)
    if not m:
        parts = slash_parts(raw)
        return (parts[0], len(parts)) if parts else None
    word = m.group(0).lower()
    count = int(m.group(1)) if m.group(1) else None
    if "trilogy" in word or "triple" in word:
        count = 3
    elif "double" in word or "&" in word:
        count = 2
    elif "tetralogy" in word or "quadrilogy" in word:
        count = 4
    base = re.sub(r"\s+", " ", SET_RE.sub(" ", t)).strip(" :-–,")
    # drop edition words ("Ultimate", "The Original Motion Picture", "Parts" ...) so the franchise name is left
    base = re.sub(r"\b(complete|essential|ultimate|masterpiece|legacy|original motion pictures?)\b", " ", base, flags=re.I)
    base = re.sub(r"\s+", " ", base).strip(" :-–,")
    base = re.sub(r"(\s+(the|parts?))+$", "", base, flags=re.I).strip(" :-–,")
    base = re.sub(r"^the\s+(?=\S+$)", "", base, flags=re.I) if base.lower().startswith("the ") and len(base.split()) == 2 else base
    return base, count


def reader(url):
    """Fetch a page as text through the reader proxy (JoBlo and blu-ray.com block GitHub directly)."""
    for attempt in range(2):
        if attempt:
            time.sleep(8)
        code, text = fetch("https://r.jina.ai/" + url, {"X-No-Cache": "true"}, timeout=90)
        if code == 200 and text:
            return text
    return ""


def disc_4k_dates(film):
    """The dates of a movie's 4K / UHD disc releases anywhere, from TMDB's physical release notes
    ("" for one with no date). Empty if there are none or TMDB can't be asked."""
    try:
        return [(r.get("release_date") or "")[:10]
                for country in tmdb(f"movie/{film['tmdb']}/release_dates").get("results", [])
                for r in country.get("release_dates", [])
                if r.get("type") == 5 and re.search(r"4k|uhd|ultra hd", (r.get("note") or "").lower())]
    except Exception:
        return []


def latest_4k_date(film, set_date):
    """Newest 4K disc release of a film. If TMDB has no 4K note, the film's 4K debut is taken to be this box set."""
    best = max((d for d in disc_4k_dates(film) if d), default=None)
    return set_date if not best or best > set_date else best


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
    parts = None
    for col in (r for r in res if norm(base) and norm(base) in norm(r.get("name"))):
        found = tmdb(f"collection/{col['id']}").get("parts", [])
        found = [p for p in found if p.get("release_date") and p["release_date"] <= d.isoformat()]
        found.sort(key=lambda p: p["release_date"])
        if count and len(found) < count:     # e.g. "Star Trek" 6 films: not the 3-film or 4-film collection
            continue
        parts = found[:count] if count else found
        break
    if not parts:
        return None
    films = []
    for p in parts:
        imdb = tmdb(f"movie/{p['id']}/external_ids").get("imdb_id")
        if imdb:
            films.append({"type": "movie", "imdb": imdb, "tmdb": p["id"], "matched": p.get("title"),
                          "year": p["release_date"][:4], "anime": is_anime(p),
                          "votes": p.get("vote_count", 0), "lang": p.get("original_language")})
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


MONTH_RE = re.compile(r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(20\d\d)$", re.I)
SHORT_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})\b")


def parse_day(text):
    """'December 01, 2026' / 'Dec. 8, 2026' / 'April 7, 2026' -> date, else None."""
    m = MONTH_RE.match(text.strip())
    if not m:
        return None
    try:
        return dt.date(int(m.group(3)), MONTHS[m.group(1)[:3].lower()], int(m.group(2)))
    except ValueError:
        return None


def bluray_month(page, discs=True):
    """The releases on one blu-ray.com calendar page: [(day, title, year)]. Each is a line like
    movies[61] = {... title: 'Jerry Maguire 4K', ... year: '1996', ... releasedate: 'December 08, 2026', ...};"""
    out = []
    for line in page.splitlines():
        line = line.strip()
        if line.startswith("movies["):
            f = dict((k, v.replace("\\'", "'")) for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", line))
            day, title = parse_day(f.get("releasedate", "")), html.unescape(f.get("title", ""))
            out.append((day, title, f.get("year", "")))
            m_id = re.search(r"\bid: (\d+)", line)
            if discs and day and m_id and f.get("title_keywords") and re.search(r"\b4K\b", title):   # remember the disc, so
                DISCS.setdefault(key4k(title, f.get("year", "")), set()).add(          # its specs can be read
                    f"{day.isoformat()}|{m_id.group(1)}|{f['title_keywords']}")
    return out


def key4k(title, year=None):
    """A name for "this film / this show" that 4K and regular Blu-ray listings share:
    'Casablanca 4K' (1942) and 'Casablanca (1942)' -> 'casablanca1942'; any season of a show -> 'euphoria'."""
    t = re.sub(r"\s*\b4K\b.*$", "", title or "").strip()
    q, y, is_tv = clean(t if (year is None or re.search(r"\(\d{4}\)", t)) else f"{t} ({year})")
    return norm(q) + ("" if is_tv or not y else str(y))


FOURK = "__4k_known__"           # every film/show any source has ever listed on 4K (never forgotten)
FIRST_4K_MONTH = (2016, 1)       # 4K Ultra HD Blu-ray started in 2016


def remember_4k(cache, today, start, found, all_entries):
    """Builds the permanent 4K memory used to keep 4K titles out of the Blu-ray (no 4K) list:
    blu-ray.com's calendar for every month since 2016 (each past month read once and kept),
    plus every title any source lists on 4K now, plus the IMDb id of every 4K title ever matched."""
    known = cache.setdefault(FOURK, {"done": [], "keys": [], "imdb": []})
    if "titles" not in known:                   # older memory without dated titles: read the months again
        known["titles"], known["done"] = {}, []
    keys, imdbs, done, titles = set(known["keys"]), set(known["imdb"]), set(known["done"]), dict(known["titles"])
    disc_done = set(cache.get(DISCS_KEY + "done", []))   # months whose disc ids are kept (read once more for them)
    todo = [(y, m) for y, m in each_month(dt.date(*FIRST_4K_MONTH, 1), start - dt.timedelta(days=1))
            if f"{y}-{m:02d}" not in done or f"{y}-{m:02d}" not in disc_done]   # months before the window: read
    #                                                                              once, keep forever
    if todo:
        print(f"Reading {len(todo)} past months of blu-ray.com's calendar once, to remember every 4K release...")
    for y, m in todo:
        code, page = fetch(f"https://www.blu-ray.com/movies/releasedates.php?year={y}&month={m}", BROWSER)
        rows = bluray_month(page if code == 200 else "")
        if rows:
            for day, t, yr in rows:
                if re.search(r"\b4K\b", t):
                    keys.add(key4k(t, yr))
                    name = re.sub(r"\s*\b4K\b.*$", "", t).strip() + (f" ({yr})" if yr.isdigit() else "")
                    if day and name:
                        titles.setdefault(BLURAY_TAG + name, day.isoformat())
            done.add(f"{y}-{m:02d}")
            disc_done.add(f"{y}-{m:02d}")
        time.sleep(1)
    cache[DISCS_KEY + "done"] = sorted(disc_done)
    for _, raw in found:                                  # every 4K title from every source this run
        if not is_bd(raw):
            keys.add(key4k(extra_title(raw) if is_extra(raw) else raw))
    for raw, v in all_entries:                            # and the IMDb id of every 4K title matched
        if not is_bd(raw) and isinstance(v, dict):
            for f in v.get("films") or [v]:
                if f.get("imdb"):
                    imdbs.add(f["imdb"])
                    if f.get("matched"):
                        keys.add(key4k(f["matched"], f.get("year")))
    keys.discard("")
    cache[FOURK] = {"done": sorted(done), "keys": sorted(keys), "imdb": sorted(imdbs), "titles": titles}
    if todo:
        print(f"  4K memory: {len(keys)} titles, {len(done)} months read")
    return keys, imdbs


def disc_dolby_vision(cache, disc, budget):
    """True / False: the blu-ray.com disc page's spec line says 'HDR: Dolby Vision, HDR10' / 'HDR: HDR10' (or the
    specs are posted with no HDR line). None: not known yet (specs not posted, page not read, or the per-run page
    limit reached); asked again next run. Known answers are kept for good."""
    _, did, kw = disc.split("|", 2)
    dv = cache.setdefault(DV_KEY, {})
    if did in dv:
        return dv[did]
    if budget[0] <= 0:
        return None
    budget[0] -= 1
    code, page = fetch(f"https://www.blu-ray.com/movies/{kw}-Blu-ray/{did}/", BROWSER)
    time.sleep(2)
    if code != 200 or not page:
        return None
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    m = re.search(r"\bHDR: ([^:]{0,80})", text)
    if m:
        dv[did] = "dolby vision" in m.group(1).lower()
    elif re.search(r"\bResolution: [^:]{0,40}\b2160p", text):      # specs posted, no HDR line: no Dolby Vision
        dv[did] = False
    else:
        return None
    return dv[did]


def years_near(year):
    """A film's year and the years either side ('1995' -> ['1994', '1995', '1996']); [None] if unknown."""
    return [str(int(year) + d) for d in (-1, 0, 1)] if str(year or "").isdigit() else [None]


def dv_upgrade(cache, entry, film_keys, first_date, budget):
    """A re-release of a film already on 4K counts as a real upgrade when blu-ray.com shows the new disc has
    Dolby Vision and every earlier 4K disc of the film did not. Returns a note for the report, or None."""
    day = dt.date.fromisoformat(entry["date"])
    latest = {}                         # a disc whose date moved is listed under both dates: keep its newest
    for d in {d for k in film_keys for d in DISCS.get(k, ())}:
        did = d.split("|")[1]
        latest[did] = max(latest.get(did, d), d)
    discs = sorted(latest.values())
    new = [d for d in discs if abs((dt.date.fromisoformat(d[:10]) - day).days) <= 14]
    old = [d for d in discs if d[:10] < (day - dt.timedelta(days=REISSUE_GRACE_DAYS)).isoformat()]
    if not new or not old:              # the earlier disc must be on blu-ray.com too, or nothing can be compared
        return None
    if not any(disc_dolby_vision(cache, d, budget) is True for d in new):
        return None
    for d in old:                       # oldest first: stop at the first earlier disc with Dolby Vision
        if disc_dolby_vision(cache, d, budget) is not False:
            return None
    return f"adds Dolby Vision (first on 4K {first_date}, HDR10 only)"


NEW_MASTER_RE = re.compile(
    r"\b(?:brand[- ]new|new|newly(?:[- ]created| struck| made)?)\s+(?:\w+\s+){0,3}?4K\s+(?:\w+\s+){0,2}?"
    r"(?:restoration|remaster|master|scan|transfer)\b|\bnewly\s+(?:restored|remastered)\s+(?:\w+\s+){0,3}?in\s+4K\b", re.I)
NOT_NEW_RE = re.compile(
    r"already (?:has|have|owns?|own) (?:the|this) (?:restoration|master|transfer|disc)|same (?:4K )?(?:restoration|master|"
    r"transfer|disc) as (?:the|its) (?:earlier|previous|older|\d{4})|previously (?:released|available) (?:4K )?"
    r"(?:restoration|master|transfer)|carries over the|existing 4K (?:restoration|master)|recycl", re.I)


def words(t):
    """'Enemy at the Gates: 25th' -> 'enemy at the gates 25th' (whole words, for matching a name in a headline)."""
    return " ".join(re.findall(r"[a-z0-9]+", (t or "").lower().replace("&", "and").replace("’", "").replace("'", "")))


def new_restoration(cache, name, years, release, budget, today):
    """Checks physicalmedia.news for a re-release's announcement and whether it says the disc has a NEW 4K
    restoration or master. Several checks must all pass:
      - an article whose headline names the film and is about a 4K disc,
      - written within a year before the release (or soon after), and giving the film's year,
      - saying 'new 4K restoration / new 4K master / newly restored in 4K' (not a 1080p disc 'from a 4K scan'),
      - and not saying the restoration is the one already out ('already has the restoration', 'same master as').
    Returns (True, words, link) / (False, why, "") once known, or None (not found yet, or not read): asked again
    each run until a month after the release. Answers are kept."""
    key = f"{norm(name)}|{release}"
    saved = cache.setdefault(RESTORED_KEY, {})
    if key in saved:
        return tuple(saved[key])
    if budget[0] <= 0 or not norm(name):
        return None
    budget[0] -= 1
    code, text = fetch("https://physicalmedia.news/wp-json/wp/v2/posts?per_page=10&_fields=link,title,date,content"
                       "&search=" + quote(f"{name} 4K"), BROWSER)
    time.sleep(2)
    try:
        posts = json.loads(text) if code == 200 else None
    except ValueError:
        posts = None
    if not isinstance(posts, list):
        return None
    day = dt.date.fromisoformat(release)
    answer = None
    for p in posts:
        if not isinstance(p, dict):
            continue
        head = html.unescape(re.sub(r"<[^>]+>", " ", (p.get("title") or {}).get("rendered", "")))
        body = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", (p.get("content") or {}).get("rendered", ""))))
        body = re.sub(r"We report on restorations[^.]*\.", " ", body)          # the site's standard blurb
        posted = str(p.get("date", ""))[:10]
        if (f" {words(name)} " not in f" {words(head)} " or not re.search(r"\b4K\b", head + " " + body[:400])
                or not (day - dt.timedelta(days=365)).isoformat() <= posted <= (day + dt.timedelta(days=30)).isoformat()
                or (years and not any(y and re.search(rf"\b{y}\b", body) for y in years))):
            continue
        if NOT_NEW_RE.search(body):
            answer = (False, "its announcement says it's the restoration already out", "")
            break
        m = next((m for m in NEW_MASTER_RE.finditer(body) if "1080p" not in body[max(0, m.start() - 40):m.end()]), None)
        if m:
            answer = (True, m.group(0), p.get("link", ""))
            break
        answer = (False, "its announcement doesn't say the 4K restoration is new", "")
    if answer is None and today > day + dt.timedelta(days=30):
        answer = (False, "no announcement found", "")
    if answer is not None:
        saved[key] = list(answer)
    return answer


def known_4k(raw, f, keys, imdbs):
    """True if this regular Blu-ray title has a 4K release that any source has ever listed."""
    if f.get("imdb") in imdbs:
        return True
    names = {key4k(extra_title(raw) if is_extra(raw) else raw)}
    if f.get("matched"):
        names.add(key4k(f["matched"], None if f.get("type") == "show" else f.get("year")))
    return bool(names & keys)


QUIET_SOURCES = set(os.environ.get("QUIET_SOURCES", "releases.com").split(","))   # blocked for good (releases.com
#   shows GitHub a "Just a moment..." check since 7 Dec 2026): a note on the summary, not the "needs attention" issue
WORLD_COUNTRIES = os.environ.get("WORLD_COUNTRIES", "UK,CA,AU,DE,FR,ES,IT").split(",")   # blu-ray.com calendars
WORLD_AHEAD_DAYS = 14   # a release up to this many days after the window is checked for an earlier date abroad


def world_dates(first, last):
    """The earliest release date in ANY country (blu-ray.com's calendar per country) of each disc out from
    `first` to `last`: {("4k" or "bd", normalised title): date}. The lists use the earliest official date anywhere
    (owner: Spider-Man: Brand New Day is out in the UK on 14 Dec, the US on the 15th)."""
    out = {}
    for c in WORLD_COUNTRIES:
        for y, m in each_month(first, last):
            try:
                code, page = fetch(f"https://www.blu-ray.com/movies/releasedates.php?year={y}&month={m}&country={c}",
                                   BROWSER)
            except Exception:
                continue
            for day, title, _ in bluray_month(page if code == 200 else "", discs=False):
                if day and first <= day <= last:
                    key = ("4k" if re.search(r"\b4K\b", title) else "bd", norm(clean(title)[0]))
                    if key not in out or day < out[key]:
                        out[key] = day
            time.sleep(1)
    return out


def earliest_anywhere(found, today, cutoff, world):
    """Moves each upcoming release to its earliest date in any country (at most WORLD_AHEAD_DAYS earlier)."""
    moved = []
    for i, (d, raw) in enumerate(found):
        if d < today:
            continue
        q = clean(re.sub(r"^\[[^\]]*\]\s*", "", raw))[0]
        kind = "bd" if raw.startswith(BD_TAGS) else "4k"
        w = world.get((kind, norm(q)))
        if w and w < d and (d - w).days <= WORLD_AHEAD_DAYS:
            found[i] = (w, raw)
            moved.append(f"{raw}: {d} -> {w}")
    if moved:
        print(f"  {len(moved)} releases are out earlier in another country:", moved[:10])
    return found


def bluray_calendar(start, cutoff):
    """Backup source 1: blu-ray.com's monthly release calendar. Each release on the page is a line like
    movies[61] = {... title: 'Jerry Maguire 4K', ... year: '1996', ... releasedate: 'December 08, 2026', ...};
    Titles marked 4K are tagged BLURAY_TAG. Regular Blu-rays are tagged BD_TAG (the popularity and
    no-4K checks happen later)."""
    out = []
    for y, m in each_month(start, cutoff):
        code, page = fetch(f"https://www.blu-ray.com/movies/releasedates.php?year={y}&month={m}", BROWSER)
        n = nbd = total = 0
        for day, title, yr in bluray_month(page if code == 200 else ""):
            total += 1
            if not day or not (start <= day <= cutoff):
                continue
            if re.search(r"\b4K\b", title):
                packaged = PACKAGING_RE.search(title)          # 'Heat 4K SteelBook': the words after 4K are cut,
                title = re.sub(r"\s*\b4K\b.*$", "", title).strip()
                if yr.isdigit():
                    title += f" ({yr})"
                out.append((day, BLURAY_TAG + title))
                if packaged:                                   # so remember it was a Steelbook / edition
                    PACKAGED.add((day.isoformat(), BLURAY_TAG + title))
                n += 1
            elif clean(title)[2]:                             # a TV show on regular Blu-ray
                out.append((day, BD_TAG + title.strip()))   # no year: it's the season's year, not the show's
                nbd += 1
            else:                                             # a movie on regular Blu-ray
                out.append((day, BD_TAG + title.strip() + (f" ({yr})" if yr.isdigit() else "")))
                nbd += 1
        print(f"  blu-ray.com {y}-{m:02d}: status {code}, {total} releases, {n} 4K + {nbd} Blu-ray in range")
        time.sleep(3)
    out.sort(key=lambda x: x[0], reverse=True)
    return out


RELEASES_DAY_RE = re.compile(r"^#+\s*(\d{1,2})(?:st|nd|rd|th)\b", re.I)
RELEASES_TITLE_RE = re.compile(r"\]\(https?://www\.releases\.com/p/[^)\s]*\)\[([^\]]+)\]")
MONTH_ABBR = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def parse_releases(text, year, month):
    """releases.com month calendar (as text): '## 8th 8th In 3 days' starts a day, then each release is
    '[image](link)[Title](link)' followed by a '4K Blu-ray' line. Releases under any other heading
    ('## Estimated January 2027', a bare year or quarter) have no exact day and are left out."""
    out, day = [], None
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    for i, line in enumerate(lines):
        if line.startswith("#"):
            m = RELEASES_DAY_RE.match(line)
            day = int(m.group(1)) if m else None
            continue
        t = RELEASES_TITLE_RE.search(line)
        if not t or not day or i + 1 >= len(lines) or lines[i + 1].lower() != "4k blu-ray":
            continue
        try:
            out.append((dt.date(year, month, day), RELEASES_TAG + html.unescape(t.group(1)).strip()))
        except ValueError:
            pass
    return out


def releases_calendar(start, cutoff):
    """Backup source 4: releases.com's 4K Blu-ray calendar, one month per page (exact days only)."""
    out = []
    for y, m in each_month(start, cutoff):
        url = f"https://www.releases.com/calendar/tv-series_movies_4k-blu-ray/{y}-{MONTH_ABBR[m - 1]}"
        got = [x for x in parse_releases(reader(url), y, m) if start <= x[0] <= cutoff]
        print(f"  releases.com {y}-{m:02d}: {len(got)} 4K releases with an exact day")
        out += got
        time.sleep(3)
    out.sort(key=lambda x: x[0], reverse=True)
    return out


PMN_URL = "https://physicalmedia.news/upcoming/"
PMN_DATE = re.compile(r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* (\d{1,2}), (\d{4})$")


def parse_physicalmedia(page):
    """physicalmedia.news: date headings ("Dec 08, 2026"), then one line per release:
    "Jerry Maguire 4K (30th Anniversary Edition) (1996) – Sony Pictures". Kept as "Jerry Maguire (1996)"
    (editions, other-language titles and the label dropped): 4K entries tagged PMN_TAG, regular Blu-rays PMN_BD_TAG."""
    out, day = [], None
    for tag, body in re.findall(r"<(h[1-6]|li)[^>]*>(.*?)</\1>", page, re.S | re.I):
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", body))).strip()
        if tag.lower().startswith("h"):
            day = parse_day(text) if PMN_DATE.match(text) else None   # an impossible date ('Sep 31') is skipped
            continue
        if not day:
            continue
        tag = PMN_TAG if re.search(r"\b4K\b", text.split(" (")[0] + " ") else PMN_BD_TAG
        name = re.sub(r"\s+[–-]\s+[^–]+$", "", text)                       # " – Label"
        years = re.findall(r"\((\d{4}(?:-\d{4})?)\)", name)
        title = re.sub(r"\s*\([^)]*\)", "", name)
        title = re.sub(r"\s*\b4K\b", "", title).strip(" :-–")
        if title:
            is_tv = clean(title)[2]               # a season's year is not the show's year: leave it out
            out.append((day, tag + title + (f" ({years[-1]})" if years and not is_tv else "")))
    return out


def physicalmedia(start, cutoff):
    """Backup source 5: physicalmedia.news's upcoming releases page (4K entries)."""
    code, page = fetch(PMN_URL, BROWSER)
    got = [x for x in parse_physicalmedia(page if code == 200 else "") if start <= x[0] <= cutoff]
    print(f"  physicalmedia.news: status {code}, {sum(1 for _, t in got if t.startswith(PMN_TAG))} 4K and "
          f"{sum(1 for _, t in got if t.startswith(PMN_BD_TAG))} Blu-ray releases in range")
    return got


def hdreport_pages():
    """HD Report addresses to try: the known page first, then the newest posts their own search
    finds for '4K release dates' (so a new page for a new year is picked up automatically)."""
    urls = [HDREPORT_URL]
    code, text = fetch("https://hd-report.com/wp-json/wp/v2/posts?search=4k%20release%20dates"
                       "&per_page=10&orderby=date&_fields=link,title", BROWSER)
    try:
        for post in (json.loads(text) if code == 200 else []):
            name = html.unescape((post.get("title") or {}).get("rendered", "")).lower()
            if "4k" in name and "release" in name and post.get("link") not in urls:
                urls.append(post["link"])
    except Exception:
        pass
    return urls[:4]


def hdreport(start, cutoff):
    """Backup source 2: HD Report's 4K release dates, combined from every release-dates page found."""
    out = []
    for url in hdreport_pages():
        code, page = fetch(url, BROWSER)
        got = parse_hdreport(page if code == 200 else "", start, cutoff)
        print(f"  hd-report: {url} status {code}, {len(got)} 4K releases in range")
        out += got
        time.sleep(2)
    out.sort(key=lambda x: x[0], reverse=True)
    return list(dict.fromkeys(out))


def parse_hdreport(page, start, cutoff):
    """Each day is a heading <h3>Dec. 8, 2026</h3> followed by <li><strong>Title (year)</strong> ...</li>
    lines. A release marked 'pushed to <date>' uses its new date; anything before the first day
    heading (the pre-order list) is ignored."""
    out, day, prev = [], None, None
    for line in page.splitlines():
        line = line.strip()
        h = re.search(r"<h[1-4][^>]*>(.*?)</h[1-4]>", line)
        if h:
            text = html.unescape(re.sub(r"<[^>]+>", "", h.group(1))).strip()
            d = parse_day(text)
            if d and prev and d < prev:                  # typo in a heading's year (e.g. 2025 for 2026)
                try:
                    d = d.replace(year=prev.year)
                except ValueError:
                    d = None
                d = d if d and d >= prev else None
            day = d
            if d:
                prev = d
            continue
        if not day or not line.startswith("<li") or "<strong>" not in line:
            continue
        name = re.search(r"<strong>(.*?)</strong>", line)
        title = html.unescape(re.sub(r"<[^>]+>", "", name.group(1))).strip() if name else ""
        when = day
        pushed = re.search(r"pushed to ([^)]*)\)", line, re.I)
        if pushed:
            p = pushed.group(1).strip()
            sd = SHORT_DATE_RE.search(p)
            if sd:
                yy = int(sd.group(3)) + (2000 if len(sd.group(3)) == 2 else 0)
                try:
                    when = dt.date(yy, int(sd.group(1)), int(sd.group(2)))
                except ValueError:
                    when = None
            else:
                when = parse_day(p)
        if title and when and start <= when <= cutoff:
            out.append((when, HDREPORT_TAG + title))
    out.sort(key=lambda x: x[0], reverse=True)     # same film twice: newest date wins
    return dedupe(out)


def load_fixes(cache):
    """Read fixes.json. A broken file never stops the run: the last good copy is used instead."""
    try:
        with open(FIXES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("the file must start with { and end with }")
    except FileNotFoundError:
        data = None
    except Exception as e:
        print(f"{FIXES_FILE} has a mistake: {e}")
        REPORT["attention"].append(f"`{FIXES_FILE}` has a mistake ({e}). The last good version was used. "
                                   "Look for a missing comma or quote near that line.")
        data = cache.get(FIXES_BACKUP)
    data = data or {}
    fixes, adds = {}, []
    for raw, o in (data.get("fixes") or {}).items():
        if isinstance(o, dict) and (o.get("skip") or o.get("imdb") or o.get("search") or isinstance(o.get("films"), list)):
            fixes[raw] = o
        else:
            REPORT["attention"].append(f"Fix for **{raw}** in `{FIXES_FILE}` isn't in a form I understand, so it was ignored.")
    for a in data.get("manual_adds") or []:
        try:
            adds.append((dt.date.fromisoformat(a["date"]), str(a["title"]).strip()))
        except Exception:
            REPORT["attention"].append(f"Manual add {a!r} in `{FIXES_FILE}` needs a \"date\" (YYYY-MM-DD) and a \"title\"; ignored.")
    if data:
        cache[FIXES_BACKUP] = data
    return fixes, adds


def is_extra(raw):
    return any(raw.startswith(t) for t in EXTRA_TAGS)


def is_bd(raw):
    return raw.startswith(BD_TAGS)


def has_4k(film):
    """True if TMDB's disc release notes show a 4K / UHD release of this movie anywhere."""
    return bool(disc_4k_dates(film))


def recheck(entry, today):
    """A title that wasn't usable is looked up again every 9 days (TMDB may have it by then)."""
    return bool(entry.get("unused")) and entry.get("checked", "") < (today - dt.timedelta(days=9)).isoformat()


def missing_id(entry):
    """A title left out for language or votes, saved before its IMDb id was kept: looked up once more, so it
    counts as already on 4K for a later box set or re-release of it."""
    return str(entry.get("unused", "")).startswith(("not English", "not popular")) and "imdb" not in entry


def min_votes(raw, entry, day):
    """How many TMDB votes a title needs before it is added (every source, JoBlo included; not your manual adds).
    A new film (made the year of its disc release or the year before) needs fewer: it's still collecting votes.
    Judged by the release date `day`, not today, so a title doesn't drop out when the calendar year changes."""
    near = lambda bar: max(bar - VOTE_GRACE, 0)       # 1000 with a 400 grace: 600+ gets in
    released = int(str(day)[:4]) if str(day)[:4].isdigit() else THIS_YEAR[0]
    year = str(entry.get("year") or "")[:4]
    recent = year.isdigit() and int(year) >= released - 1
    if is_bd(raw):
        if entry.get("type") == "show":
            return near(BD_SHOW_MIN_VOTES)
        return BD_MOVIE_MIN_VOTES if recent else near(BD_OLD_MOVIE_MIN_VOTES)
    return NEW_4K_MIN_VOTES if recent else near(EXTRA_MIN_VOTES)


NEW_IMDB_MIN_VOTES = int(os.environ.get("NEW_IMDB_MIN_VOTES", "5000"))   # a NEW film (this year or last) on disc is
#   popular enough with this many IMDb votes, whatever TMDB says: TMDB's votes come in slowly for new films
#   (owner, 10 Dec: Sense and Sensibility (2026) had 200 TMDB votes but 15,000 on IMDb). Older films: TMDB only.
_IMDB_SEEN = {}
OLD_IMDB_MIN_VOTES = int(os.environ.get("OLD_IMDB_MIN_VOTES", "20000"))   # an OLDER film: popular with this many
#   IMDb votes when TMDB's are short (owner, 10 Dec: Detroit Rock City, 486 TMDB / 42,000 IMDb; owner set 20,000)



def enough_votes(raw, entry, day):
    """Popular enough for the disc lists: TMDB votes at min_votes; or a new film's day-one major-studio disc, a new
    film with NEW_IMDB_MIN_VOTES IMDb votes, or an older film with OLD_IMDB_MIN_VOTES IMDb votes (TMDB has far fewer
    users: Detroit Rock City 486 vs 42,000). Any disc in the lists' window, whenever it came out."""
    if (entry.get("votes") or 0) >= min_votes(raw, entry, day):
        return True
    released = int(str(day)[:4]) if str(day)[:4].isdigit() else THIS_YEAR[0]
    year = str(entry.get("year") or "")[:4]
    imdb = entry.get("imdb") or ""
    if not (year.isdigit() and imdb.startswith("tt")):
        return False
    new = int(year) >= released - 1
    # (owner, 10 Dec: discs the lists are missing go in too, at their own date: no release-day limit)
    if new and day_one_disc(entry, day):
        return True
    need = NEW_IMDB_MIN_VOTES if new else OLD_IMDB_MIN_VOTES
    if need <= 0:
        return False
    if not _IMDB_SEEN:                           # read IMDb's file once a run: every title's votes
        try:
            imdb_votes([])
            for line in _IMDB_FILE[0].splitlines():
                k, _, rest = line.partition("\t")
                if k.startswith("tt"):
                    _IMDB_SEEN[k] = int(rest.rsplit("\t", 1)[-1] or 0)
        except Exception as e:
            print("  IMDb votes unreadable:", e)
        _IMDB_SEEN.setdefault("", 0)             # read (or failed): don't try again this run
    if _IMDB_SEEN.get(imdb, 0) >= need:
        return True
    return False


DAY_ONE_DAYS = int(os.environ.get("DAY_ONE_DAYS", "7"))
_DAY_ONE = {}


def day_one_disc(entry, day):
    """A major studio's new film out on disc within DAY_ONE_DAYS of its first release anywhere (cinema, digital or
    TV): popular enough with no votes, as it has had no time to collect any (owner, 10 Dec: Batman: Knightfall
    Part 2, Warner Bros., disc 14 Dec, digital 15 Dec, 0 votes). Only the major studios (VOD_MAJOR_STUDIOS), so
    cheap direct-to-video films still need their votes. One TMDB call per such film a run."""
    mid = entry.get("tmdb")
    if entry.get("type") != "movie" or not mid:
        return False
    key = (mid, str(day))
    if key not in _DAY_ONE:
        _DAY_ONE[key] = False
        try:
            f = tmdb(f"movie/{mid}", append_to_response="release_dates") or {}
        except Exception:
            f = {}
        firsts = [(r.get("release_date") or "")[:10] for c in (f.get("release_dates") or {}).get("results") or []
                  for r in c.get("release_dates") or [] if r.get("type") in (1, 2, 3, 4, 6)]
        firsts = [x for x in firsts if x] or ([f["release_date"]] if f.get("release_date") else [])
        first = min(firsts) if firsts else ""
        names = [c.get("name", "").strip() for c in f.get("production_companies") or []]
        studio = next((st for st, pattern in VOD_MAJOR_STUDIOS if any(re.match(pattern, n, re.I) for n in names if n)), None)
        if studio and 99 not in [g.get("id") for g in f.get("genres") or []] and (
                not first or first >= (dt.date.fromisoformat(str(day)[:10]) - dt.timedelta(days=DAY_ONE_DAYS)).isoformat()):
            print(f"  day-one disc of a {studio} film (first out {first or 'with the disc'}):", entry.get("matched"))
            _DAY_ONE[key] = True
    return _DAY_ONE[key]


def not_english(entry):
    return ENGLISH_ONLY and entry.get("lang") not in (None, "", "en")


def extra_title(raw):
    return raw.split("] ", 1)[1]


def auto_set(raw, d):
    """Work out a box set's films: TMDB collection first, then the set's blu-ray.com page."""
    info = box_info(raw)
    if not info or not info[0]:
        return None
    base, count = info
    films, source = None, "TMDB collection"
    parts = slash_parts(raw)
    if parts and not SET_RE.search(raw):                               # "Film A / Film B": the films are named
        films = [f for f in (search_kinds(x, None, False, ["movie"]) for x in parts) if f] or None
        source = "its titles"
    if not films:
        films = tmdb_collection_films(base, count, d)
        source = "TMDB collection"
    if not films and not ARCHIVE_PASS[0]:     # older sets (all-time list): TMDB only, their films are in the memory anyway
        films = bluray_set_films(re.sub(r"\([^)]*\)", " ", raw).replace("4K", " ").strip())
        source = "blu-ray.com"
    if not films and not count and re.search(r"complete (collection|series)", raw, re.I):
        show = match(base + ": The Complete Series")                   # "Game of Thrones: The Complete Collection" is the show itself
        if show and show.get("type") == "show":
            return show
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


def find_list_id(name, fixed_id=None, required=True):
    if fixed_id:
        return fixed_id
    for attempt in range(3):                 # a passing MDBList hiccup (timeout, 5xx) is tried again
        try:
            r = requests.get(f"{MDB}/lists/user", params={"apikey": MDB_KEY}, timeout=30)
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 + attempt * 10)
            continue
        print("MDBList lists lookup:", r.status_code)
        if r.status_code < 500 or attempt == 2:
            break
        time.sleep(5 + attempt * 10)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict):
        data = data.get("lists") or data.get("data") or []
    same = [l for l in data if l.get("name") == name]
    if len(same) > 1:
        sys.exit(f"You have {len(same)} lists called {name!r} (ids {[l.get('id') for l in same]}). "
                 "Delete or rename the old one so the right list gets filled.")
    if same:
        print("Using list", repr(name), "id", same[0]["id"])
        return same[0]["id"]
    names = [l.get("name") for l in data]
    msg = f"List {name!r} not found. Create a STATIC list with that exact name on mdblist.com. Your lists: {names}"
    if required:
        sys.exit(msg)
    print(msg)
    return None


LIMIT_HELP = ("If it says the daily API limit is exceeded, wait until tomorrow and run it again: "
              "the next run carries on where this one stopped.")


NOT_FOUND = set()       # "type:imdb" of every title sent in an add that MDBList answered partly "not_found"


def mdb_items_call(list_id, action, entries):
    """One MDBList call for many titles (counts once against the daily limit)."""
    one = lambda e: ({"tmdb": BY_TMDB[f'{e["type"]}:{e["imdb"]}']} if f'{e["type"]}:{e["imdb"]}' in BY_TMDB
                     else {"imdb": e["imdb"]})        # MDBList knows a few new shows only by TMDB id (Garfield)
    body = {"movies": [one(e) for e in entries if e["type"] == "movie"],
            "shows": [one(e) for e in entries if e["type"] == "show"]}
    for attempt in range(3):              # a passing MDBList hiccup (timeout, 5xx) is tried again; the daily limit isn't
        try:
            r = requests.post(f"{MDB}/lists/{list_id}/items/{action}", params={"apikey": MDB_KEY},
                              json=body, timeout=60)
        except requests.RequestException as e:
            print(f"   MDBList {action}: error {e}")
            if attempt < 2:
                time.sleep(5 + attempt * 10)
                continue
            return False
        print(f"   MDBList {action} ({len(entries)}):", r.status_code, r.text[:160])
        if r.status_code >= 500 and attempt < 2:
            time.sleep(5 + attempt * 10)
            continue
        if action == "add" and r.status_code in (200, 201):
            try:
                nf = (r.json().get("not_found") or {})
                if any(isinstance(n, int) and n > 0 for n in nf.values()):
                    NOT_FOUND.update(f'{e["type"]}:{e["imdb"]}' for e in entries)   # one of these: which isn't said
            except Exception:
                pass
        return r.status_code in (200, 201)
    return False


def mdb_list_items(list_id):
    """What is really in the list right now, or None if it can't be read. Read page by page (offset) until a
    page brings nothing new, so a long list is read in full even if MDBList returns only part of it at a time."""
    out, seen = [], set()
    for _ in range(50):
        try:
            r = requests.get(f"{MDB}/lists/{list_id}/items",
                             params={"apikey": MDB_KEY, "limit": 5000, "offset": len(out)}, timeout=60)
            print("MDBList read list:", r.status_code)
            if r.status_code != 200:
                return None
            data = r.json()
        except Exception as e:
            print("MDBList read list failed:", e)
            return None
        groups = ([("movie", data.get("movies") or []), ("show", data.get("shows") or [])]
                  if isinstance(data, dict) else [(None, data if isinstance(data, list) else [])])
        new = []
        for kind, rows in groups:
            for it in rows:
                if not isinstance(it, dict):
                    continue
                imdb = it.get("imdb_id") or (it.get("ids") or {}).get("imdb")
                t = kind or ("show" if str(it.get("mediatype", "")).lower() in ("show", "tv") else "movie")
                if not imdb:                          # added by TMDB id (MDBList has no IMDb id for it): our key
                    tm = it.get("tmdb_id") or (it.get("ids") or {}).get("tmdb") or it.get("id")
                    imdb = next((k.split(":", 1)[1] for k, v in BY_TMDB.items()
                                 if k.startswith(t + ":") and str(v) == str(tm)), None)
                if imdb and (t, imdb) not in seen:
                    seen.add((t, imdb))
                    new.append({"type": t, "imdb": imdb})
        if not new:                  # an empty page, or the same page again (offset not supported): done
            break
        out += new
    return out


def batches(entries, size):
    """Split into calls of up to `size` titles. Films and shows are never mixed in one call,
    so the newest-first order the titles are sent in is the order they get in the list."""
    cur = []
    for e in entries:
        if cur and (len(cur) >= size or cur[-1]["type"] != e["type"]):
            yield cur
            cur = []
        cur.append(e)
    if cur:
        yield cur


def prefetch(found, cache, overrides, today):
    """Speed-up only: ask TMDB about the titles that need looking up, several at a time.
    The answers are remembered, so the normal one-by-one pass below runs on them instantly. Nothing is
    decided here (no list, cache, order or report changes), so the result is exactly the same as without it."""
    todo, seen = [], set()
    for d, raw in found:
        if raw in seen or raw in overrides:
            continue
        seen.add(raw)
        e = cache.get(raw)
        if isinstance(e, dict) and e.get("v") == MATCH_VERSION and not recheck(e, today) and not missing_id(e):
            continue
        title = extra_title(raw) if is_extra(raw) else raw
        if is_bd(raw) and box_info(title):
            continue
        todo.append((d, title))
    if TMDB_WORKERS <= 1 or len(todo) < 2:
        return

    def ask(item):
        d, title = item
        try:
            info = box_info(title)
            parts = slash_parts(title)
            if parts and not SET_RE.search(title):
                for x in parts:
                    search_kinds(x, None, False, ["movie"])
            if info:
                if info[0]:
                    order_set(tmdb_collection_films(info[0], info[1], d) or [], d)
            else:
                match(title)
        except Exception:
            pass                       # the normal pass asks again and handles the error properly

    print(f"Looking up {len(todo)} titles on TMDB, {TMDB_WORKERS} at a time...")
    report = copy.deepcopy(REPORT)
    with contextlib.redirect_stdout(io.StringIO()), ThreadPoolExecutor(TMDB_WORKERS) as pool:
        list(pool.map(ask, todo))         # quietly: the normal pass prints everything, in order
    REPORT.clear()
    REPORT.update(report)


# ---- the VOD list: films out to watch at home (digital: any streaming service, rent or buy) for the FIRST time,
# anywhere in the world, in the last VOD_DAYS days. English-language films only (the film's own language). Not JoBlo:
# TMDB's "Digital" release dates (every country) plus release-date sites (blu-ray.com digital, DVDsReleaseDates,
# Rotten Tomatoes at home); a film's date is the EARLIEST any of them gives. Popularity: IMDb votes.
# PREVIEW ONLY until VOD_LIVE=1: the nightly run leaves it alone, the Simulation shows it in full.
VOD_LIST_NAME = os.environ.get("MDBLIST_VOD_LIST_NAME", "Latest VOD Releases")
VOD_LIVE = os.environ.get("VOD_LIVE", "0") != "0"
VOD_DAYS = max(1, int(os.environ.get("VOD_DAYS", "30")))        # rolling window: today and the 29 days before
VOD_AHEAD_DAYS = int(os.environ.get("VOD_AHEAD_DAYS", "1"))     # ...plus tomorrow: a cinema film goes in the day before it
#   comes home; anything streaming (films, TV, straight to VOD) only on its release day (owner, 9 Dec: Timberlake)
VOD_MAX_PAGES = int(os.environ.get("VOD_MAX_PAGES", "25"))      # TMDB result pages read at most (20 films a page)
VOD_SCAN_VOTES = int(os.environ.get("VOD_SCAN_VOTES", "10"))    # TMDB films looked at (tiny ones skipped)
VOD_IMDB_MIN_VOTES = int(os.environ.get("VOD_IMDB_MIN_VOTES", "1000"))   # popularity: IMDb votes (they come in far
IMDB_RATINGS_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"     # sooner than TMDB's), IMDb's public file
SYNCED_VOD = "__synced_vod__"
VOD_RECHECK = "__vod_recheck__"   # VOD titles that dropped out, looked up again on TMDB for 30 days (owner: Hamish)
VOD_HIST = "__vod_history__"   # imdb -> date and title of what the VOD list held, for the removal reasons
VOD_STREAMER_IDS = "8|9|350|337|1899|384|15|531|386|387|29|39|207|99|526|11|43|73"   # TMDB's ids: Netflix, Prime Video, Apple TV+, Disney+, Max,
#                                                         HBO Max, Hulu, Paramount+, Peacock (Premium / Plus),
#   Sky Go, NOW, The Roku Channel, Shudder, AMC+, MUBI, Starz, Tubi
# A streaming service's OWN film (made by it, no cinema release first, feature length) needs NO votes:
# it goes in on its first day. Its documentaries and stand-up specials still need the votes.



def first_digital(release_dates):
    """The first Digital (type 4) release TMDB knows, in any country: (date, country) or (None, None)."""
    days = sorted((r["release_date"][:10], c.get("iso_3166_1") or "?") for c in (release_dates or {}).get("results") or []
                  for r in c.get("release_dates") or [] if r.get("type") == 4 and r.get("release_date"))
    return days[0] if days else (None, None)


def bluray_digital(start, today):
    """Backup VOD source: blu-ray.com's digital release calendar (the same page format as its disc calendar).
    New films only (made the year of release or the year before); TV is left out. [(day, title, year)]"""
    out = []
    for y, m in each_month(start, today):
        code, page = fetch(f"https://www.blu-ray.com/digital/releasedates.php?year={y}&month={m}", BROWSER)
        n = total = 0
        for day, title, yr in bluray_month(page if code == 200 else "", discs=False):
            total += 1
            q, _, is_tv = clean(title)
            if not day or not (start <= day <= today) or is_tv or not q or not yr.isdigit() or int(yr) < day.year - 1:
                continue
            out.append((day, q, int(yr)))
            n += 1
        print(f"  blu-ray.com digital {y}-{m:02d}: status {code}, {total} releases, {n} new films in range")
        time.sleep(3)
    return out


VOD_FOREIGN_MIN_VOTES = 10000  # a non-English cinema film needs this many IMDb votes,
VOD_ASIAN_MIN_VOTES = 25000    # one from Asia this many, and a US/UK cinema release first (owner; Hope, Neon).
SOUTH_ASIAN_LANGS = set("hi ta te ml kn bn mr pa gu ur si ne or as".split())   # left out completely (fan
SOUTH_ASIAN_COUNTRIES = set("IN PK BD LK NP BT MV".split())                    # vote campaigns inflate votes)
ASIAN_COUNTRIES = set("AF AM AZ BD BH BN BT CN CY GE HK ID IL IN IQ IR JO JP KG KH KP KR KW KZ LA LB LK MM MN MO MV "
                      "MY NP OM PH PK PS QA SA SG SY TH TJ TL TM TR TW UZ VN YE AE".split())
VOD_DISCS = "__vod_discs__"   # TMDB id -> "disc date" (blu-ray.com) or "none|day checked"
DISC_MEMO = {}                 # the same, for this run (loaded from / saved to the cache by update_vod)
DISC_RECHECK_DAYS = 7          # a film with no disc found is looked up again after this many days


def bluray_disc_date(title, year, today):
    """The earliest Blu-ray of this film on blu-ray.com (any country), as "YYYY-MM-DD", or None. Catches a film
    already out on disc that TMDB has no disc date for (Eureka: Blu-ray Aug 2025, TMDB knew nothing)."""
    q = quote(title)
    code, page = fetch("https://www.blu-ray.com/search/?quicksearch=1&quicksearch_country=all"
                       f"&quicksearch_keyword={q}&section=bluraymovies", BROWSER)
    if code != 200:
        raise RuntimeError(f"blu-ray.com search status {code}")
    pages = []
    for url, name, yr in re.findall(r'href="(https://www\.blu-ray\.com/movies/[^"]+/\d+/)" title="([^"]+?) \((\d{4})[^)]*\)"', page):
        if norm(html.unescape(name)) == norm(title) and year and abs(int(yr) - year) <= 1 and url not in pages:
            pages.append(url)
    days = []
    for url in pages[:4]:
        time.sleep(2)
        code, page = fetch(url, BROWSER)
        m = re.search(r"Release Date (\w+ \d{1,2}, \d{4})", page or "") if code == 200 else None
        day = parse_day(m.group(1)) if m else None
        if day and day <= today:
            days.append(day.isoformat())
    return min(days) if days else None


def disc_before(e, start, today):
    """blu-ray.com's earliest disc date of this film, remembered between runs; None if none is known."""
    key = str(e["tmdb"])
    known = DISC_MEMO.get(key)
    if known and not known.startswith("none|"):
        return known
    if known and (today - dt.date.fromisoformat(known[5:])).days < DISC_RECHECK_DAYS:
        return None
    try:
        day = bluray_disc_date(re.sub(r" \(\d{4}\)$", "", e["title"]), e.get("year"), today)
    except Exception as err:
        print(f"  blu-ray.com search failed for {e['title']}: {err}")
        return None
    DISC_MEMO[key] = day or f"none|{today.isoformat()}"
    time.sleep(2)
    return day


def vod_entry(mid, start, today, site=None, original=None):
    """One TMDB film -> (entry, why). `why` is None if it qualifies so far (IMDb votes are checked after), else why
    it's left out (entry is then still filled in as far as known, for the report). `site`: (date, site name) from a
    release-date site; the film's VOD date is the EARLIEST of TMDB's (any country) and the sites'."""
    f = tmdb(f"movie/{mid}", append_to_response="release_dates,external_ids,keywords,credits")
    if not f:
        return {"title": str(mid), "date": (site or ("",))[0], "votes": 0}, "no TMDB details"
    title = f.get("title") or f.get("original_title") or str(mid)
    if not re.search(r"[A-Za-z]", title):               # TMDB gave a non-English title (Hebrew...): its English one
        if re.search(r"[A-Za-z]", f.get("original_title") or ""):
            title = f["original_title"]
        else:
            tr = (tmdb(f"movie/{mid}/translations") or {}).get("translations") or []
            alt = (tmdb(f"movie/{mid}/alternative_titles") or {}).get("titles") or []
            title = next((t["data"]["title"] for t in tr if t.get("iso_639_1") == "en"
                          and re.search(r"[A-Za-z]", (t.get("data") or {}).get("title") or "")),
                         next((a["title"] for a in alt if a.get("iso_3166_1") in ("US", "GB")
                               and re.search(r"[A-Za-z]", a.get("title") or "")), title))
    day, where = first_digital(f.get("release_dates"))
    src = f"TMDB, {where}" if day else ""
    if site and (not day or site[0] < day):
        day, src = site
    listed = LISTED_DATES.get(str(mid))
    if listed and (not day or listed < day) and listed <= today.isoformat():
        day, src = listed, (src + "; " if src else "") + "date it was listed under (a source moved it later)"
        #   (owner, 12 Dec: Digger was out at home on 9 Dec, then TMDB moved its US date to 29 Dec and it dropped out)
    year = (f.get("release_date") or "")[:4]
    entry = {"type": "movie", "imdb": (f.get("external_ids") or {}).get("imdb_id") or f.get("imdb_id"),
             "date": day or "", "where": src, "tmdb": mid, "tmdb_votes": f.get("vote_count") or 0, "votes": 0,
             "title": (f"{title} ({year})" if year else title),
             "year": int(year) if year.isdigit() else None, "lang": f.get("original_language")}
    entry["doc"] = 99 in [g.get("id") for g in f.get("genres") or []]
    entry["anime"] = is_anime(f)            # (anime is never added: not even a big one on Netflix via Trakt)
    if not day:
        return entry, "no home release date yet"
    if day < start.isoformat():
        return entry, f"already out at home before ({day}, {src})"
    if day > today.isoformat():
        return entry, f"not out yet ({day}, {src})"
    if not entry["imdb"]:
        return entry, "no IMDb id on TMDB"
    if not_english(entry):                                      # a foreign-language CINEMA film can still go in
        if not any(r.get("type") in (2, 3) and (r.get("release_date") or "9")[:10] < day   # (10,000+ IMDb votes,
                   for c in (f.get("release_dates") or {}).get("results") or []          #  checked later)
                   for r in c.get("release_dates") or []):
            return entry, "not English"
        origin = f.get("origin_country") or [c.get("iso_3166_1") for c in f.get("production_countries") or []]
        asian = sorted(set(origin) & ASIAN_COUNTRIES)
        if entry.get("lang") in SOUTH_ASIAN_LANGS or set(origin) & SOUTH_ASIAN_COUNTRIES:
            return entry, f"not English (South Asian: {entry.get('lang')}, {', '.join(sorted(origin)) or '?'})"
        if asian and not any(r.get("type") in (2, 3) and (r.get("release_date") or "9")[:10] < day
                             for c in (f.get("release_dates") or {}).get("results") or [] if c.get("iso_3166_1") in ("US", "GB")
                             for r in c.get("release_dates") or []):
            return entry, f"not English (from {', '.join(asian)}, no US/UK cinema release first)"
        entry["foreign"] = True
        entry["asian"] = bool(asian)
    if is_anime(f):
        return entry, "anime"
    shown = sorted((r["release_date"][:10], c.get("iso_3166_1") or "?")      # in cinemas long before its "first"
                   for c in (f.get("release_dates") or {}).get("results") or []   # home date: TMDB just missed its
                   for r in c.get("release_dates") or [] if r.get("type") in (2, 3) and r.get("release_date"))
    if (shown and str(mid) not in LISTED_DATES and VOD_LATE_HOME_DAYS
            and (dt.date.fromisoformat(day) - dt.date.fromisoformat(shown[0][0])).days > VOD_LATE_HOME_DAYS):
        #   earlier digital release (owner, 12 Dec: Audrey's Children, in cinemas March 2025, long on Peacock and
        #   Prime Video, came in with a 2026 home date). Cinema films are at home within months.
        return entry, (f"already out at home before, most likely (in cinemas {shown[0][0]}, {shown[0][1]}: "
                       f"over {VOD_LATE_HOME_DAYS} days before this home date)")
    for kind, label in ((5, "on disc"), (6, "on TV")):          # out on DVD/Blu-ray, or shown on TV, before the
        seen = sorted((r["release_date"][:10], c.get("iso_3166_1") or "?")   # window: already at home somewhere
                      for c in (f.get("release_dates") or {}).get("results") or []
                      for r in c.get("release_dates") or [] if r.get("type") == kind and r.get("release_date"))
        if seen and seen[0][0] < start.isoformat():
            return entry, f"already out at home before ({label} {seen[0][0]}, {seen[0][1]})"
    if not entry["year"] or entry["year"] < int(day[:4]) - VOD_MAX_AGE_YEARS:
        return entry, "older film (at home long before)"        # an old film's "first" home date is a data slip
    #   (A Christmas Story, 1983). A festival film first out at home a year or two after its premiere is let in;
    #   judged by the film's year, not its earliest premiere (some festival dates on TMDB are far too early).
    kind = not_a_film(f)
    if kind:
        return entry, kind
    entry["streaming"] = streaming_service(f, day, original)
    entry["pickup"] = f.get("_pickup")
    entry["studio"] = None if entry["streaming"] else studio_film(f, day)
    cinema = any(r.get("type") in (2, 3) and (r.get("release_date") or "9")[:10] < day
                 for c in (f.get("release_dates") or {}).get("results") or [] for r in c.get("release_dates") or [])
    types = cinema_types(f, day)
    notes = " ".join(r.get("note", "") for c in (f.get("release_dates") or {}).get("results") or []
                     for r in c.get("release_dates") or [] if r.get("type") == 4)
    on_service = next((svc for svc, pat in VOD_ORIGINAL_MAKERS if svc not in VOD_SMALL_SERVICES
                       and re.search(pat.replace("^", r"\b"), notes, re.I)), None)
    limited = cinema and (bool(entry["streaming"]) or (3 not in types and bool(on_service)))   # a short cinema
    #   run, then a streaming service (The Mosquito Bowl: limited, then Netflix)
    entry["streaming_after_limited"] = on_service if limited and not entry["streaming"] else None
    cinema = cinema and not limited
    svc = (entry["streaming"] or f.get("_service") or (on_service if limited else "") or "").split(",")[0].replace(" original", "")
    entry["kind"] = ("Cinema → VOD" if cinema else f"Limited cinema → Streaming ({svc})" if limited else
                     f"Streaming ({svc})" if svc else
                     f"Straight to VOD ({entry['studio']})" if entry["studio"] else "Straight to VOD")
    return entry, None


# a streaming service's own films: its name in the film's production companies (not release notes: those only say where it streams)
VOD_ORIGINAL_MAKERS = [
    ("Netflix", r"^netflix"),
    ("Prime Video", r"^amazon (mgm )?studios|^amazon prime video|^prime video|^amazon content services"),
    ("Apple TV+", r"^apple (studios|original films|tv\+?)"),
    ("Disney+", r"^disney\+|^disney plus|^disney branded television"),
    ("Max", r"^hbo max|^max original|^max$"),
    ("Hulu", r"^hulu"),
    ("Paramount+", r"^paramount\+|^paramount plus"),
    ("Peacock", r"^peacock"),
    ("Sky", r"^sky( (cinema|originals?|studios|uk|deutschland|italia|nordic|arts|kids|max|showcase)\b|$)"),
    ("BritBox", r"^britbox"),   # UK shows and films (BBC, ITV, Channel 4): its own are in (owner)
    #   Sky's own films come from several Sky arms: Sky / Sky Cinema / Sky Original / Sky Studios / Sky UK /
    #   Sky Deutschland / Sky Italia... (not Skydance, a separate company)
    # Smaller services: their own film goes in on day one only if a known actor leads it (see VOD_SMALL_SERVICES);
    # otherwise it's left out (the list is about the latest: no late entry). Lionsgate+ has no exclusive films.
    ("The Roku Channel", r"^(the )?roku"),
    ("Shudder", r"^shudder"),
    ("AMC+", r"^amc\+|^amc plus"),
    ("MUBI", r"^mubi"),
    ("Starz", r"^starz"),
    ("Tubi", r"^tubi"),
]
# Smaller services (AMC+ isn't one: no votes, owner): their own film goes in on day one only with a known lead
# actor, in this many well-known films/shows (Tubi 2: Siena Agudong, Sidelined 3); otherwise it's left out.
# A straight-to-VOD film (no cinema release first) made by a major studio goes in on day one, no votes (owner:
# Batman: Knightfall Part 2, a DC animated film, has 0 votes on its release day). Their cheap direct-to-video
# arms (Universal 1440, Sony Pictures Worldwide Acquisitions...) are NOT in this list.
VOD_MAJOR_STUDIOS = [
    ("Warner Bros.", r"^warner bros\.? (pictures|animation|entertainment)$|^dc (entertainment|studios|comics)$"),
    ("Disney", r"^walt disney (pictures|animation studios)$|^pixar|^marvel (studios|animation)|^lucasfilm"),
    ("20th Century", r"^20th century (studios|fox)$|^searchlight pictures$"),
    ("Universal", r"^universal pictures$|^dreamworks animation$|^illumination|^focus features$"),
    ("Sony", r"^columbia pictures$|^sony pictures (animation|entertainment)$|^screen gems$|^tristar pictures$"),
    ("Paramount", r"^paramount (pictures|animation)$|^nickelodeon movies$"),
]
VOD_STUDIO_IDS = "174|2785|9993|128064|2|3|420|1|127928|25|33|521|6704|5|2251|4|2348"   # TMDB ids of those studios:
#   Warner Bros. Pictures / Animation, DC Entertainment / Studios, Walt Disney Pictures, Pixar, Marvel Studios,
#   Lucasfilm, 20th Century Studios / Fox, Universal, DreamWorks Animation, Illumination, Columbia,
#   Sony Pictures Animation, Paramount, Nickelodeon Movies (found even with 0 votes)
VOD_UPCOMING_DAYS = int(os.environ.get("VOD_UPCOMING_DAYS", "7"))   # the summary also shows films coming this soon
VOD_SMALL_SERVICES = {"The Roku Channel": 3, "Shudder": 3, "MUBI": 3, "Starz": 3, "Tubi": 2}
IMDB_RATING = {}        # IMDb id -> average rating, filled by imdb_votes
VOD_LATE_HOME_DAYS = int(os.environ.get("VOD_LATE_HOME_DAYS", "365"))   # in cinemas longer ago than this: already at home
LISTED_DATES = {}       # TMDB id -> date of a film already in the VOD list: a later date from a source doesn't move it
WON_ORIGINALS = set()   # (day, lower-case title) of films What's on Netflix calls Netflix originals
VOD_MAX_AGE_YEARS = int(os.environ.get("VOD_MAX_AGE_YEARS", "3"))   # first released more than this long before its
#   "first" home date: TMDB's date is a slip, not a real first release (festival films often wait a year or two)
VOD_MIN_MINUTES = int(os.environ.get("VOD_MIN_MINUTES", "70"))   # a streaming original must be feature length


NOT_FILM_WORDS = re.compile(r"\bconcert|live performance|music tour|wrestling|\bwwe\b|\baew\b|\bufc\b|boxing match|"
                            r"pay-per-view|sports event|television special|tv special|holiday special|christmas special|"
                            r"variety show|award show|awards ceremony|talk show|telethon|parade", re.I)
NOT_FILM_TITLE = re.compile(r"^(WWE|AEW|UFC|NBA|NFL|NHL|MLB|WNBA|NJPW|TNA)\b|\bLive (in|at|from)\b|\b(the )?(last|final|farewell) "
                            r"(show|concert|tour)\b|\bin concert\b|\bthe tour\b|\bholiday spectacular\b|\bspecial$|^the [\w.'&-]+ show$", re.I)


def not_a_film(f):
    """Concerts, wrestling and other sports events, and TV specials (variety shows, holiday specials) are left out."""
    title = f.get("title") or f.get("original_title") or ""
    words = " ".join(k.get("name", "") for k in (f.get("keywords") or {}).get("keywords") or [])
    if NOT_FILM_TITLE.search(title) or NOT_FILM_WORDS.search(words):
        return "not a film (concert, sports event or TV special)"
    return None


def cinema_types(f, day):
    """Cinema release types (2 limited, 3 wide) before `day`, judged by the US and UK when either had one (Ray Gunn:
    limited in the US and UK, then Netflix, though wide in Australia and Germany); otherwise by every country."""
    rows = [(c.get("iso_3166_1"), r.get("type")) for c in (f.get("release_dates") or {}).get("results") or []
            for r in c.get("release_dates") or [] if r.get("type") in (2, 3) and (r.get("release_date") or "9")[:10] < day]
    home = [t for c, t in rows if c in ("US", "GB")]
    return home or [t for _, t in rows]


def streaming_service(f, day, original=None):
    """The major streaming service whose OWN film (original) this is, or None. It must have had no cinema release
    before it came out at home (a festival premiere doesn't count), be made by the service (its production company
    names it; `original`: a site already says so, e.g. What's on Netflix), be feature length
    (TV specials and shorts are out; a runtime not known yet is let through), and not be a documentary or a
    stand-up special. Being merely available on a service isn't enough."""
    before = cinema_types(f, day)
    names = [c.get("name", "") for c in f.get("production_companies") or []]
    made_by = next((svc for svc, pat in VOD_ORIGINAL_MAKERS if any(re.match(pat, n.strip(), re.I) for n in names if n)), None)
    if 3 in before:
        return None              # a cinema film coming home. (Only a LIMITED cinema run first, e.g. Netflix's
    #                              The Mosquito Bowl for awards, then a service: still a streaming film; below.)
    doc = 99 in [g.get("id") for g in f.get("genres") or []]   # a documentary: only a big one, about or with a
    #   well-known person (TMDB lists them as its cast: Rob Lowe: The Outsider), goes in (owner: "big docs")
    words = " ".join(k.get("name", "") for k in (f.get("keywords") or {}).get("keywords") or []).lower()
    if "stand-up" in words or "stand up comedy" in words:
        return None                                                       # stand-up special
    if f.get("runtime") and f["runtime"] < VOD_MIN_MINUTES:
        return None                                                       # a TV special or a short
    if original and not doc:
        return original
    names = [c.get("name", "") for c in f.get("production_companies") or []]   # who MADE it. (TMDB's release
    #   notes only say where a film streams: cheap pickups like Sidelined 3 looked like Prime Video originals.)
    for service, pattern in VOD_ORIGINAL_MAKERS:
        if any(re.match(pattern, n.strip(), re.I) for n in names if n):
            if doc and service not in VOD_SMALL_SERVICES:
                if service in TRUE_CRIME_SERVICES and true_crime(f):   # its own true-crime doc: day one (owner)
                    return f"{service} true-crime documentary"
                if auto_doc(f, service) or big_service_doc(f, service):
                    return f"{service} documentary"
                f["_pickup"] = f"{service} documentary ({f.get('_fame') or 'not famous'}); {DOC_RULE}"
                f["_service"] = service
                return None
            if service in VOD_SMALL_SERVICES:
                star, best = known_actor(f, need=VOD_SMALL_SERVICES[service])
                f["_pickup"] = f"{service} original; best-known lead: {best}"
                return f"{service} original, with {star}" if star else service   # no known lead: left out
            return service
    notes = [r.get("note", "") for c in (f.get("release_dates") or {}).get("results") or []
             for r in c.get("release_dates") or [] if r.get("type") == 4]
    for service, pattern in VOD_ORIGINAL_MAKERS:   # only streaming there (a pickup, e.g. The Gallerist on Netflix):
        if service not in VOD_SMALL_SERVICES and any(re.search(pattern.replace("^", r"\b"), n.strip(), re.I) for n in notes if n):
            if doc and service in TRUE_CRIME_SERVICES and true_crime(f):   # a Netflix true-crime doc: day one
                return f"{service} true-crime documentary"
            if doc:
                if auto_doc(f, service) or big_service_doc(f, service):
                    return f"{service} documentary"
                f["_pickup"] = f"streams on {service} ({f.get('_fame') or 'not famous'}); {DOC_RULE}"
                f["_service"] = service
                return None
            star, best = known_actor(f)              # day one, if a known actor leads it; otherwise it stays out
            f["_pickup"] = f"streams on {service}; best-known lead: {best}"
            f["_service"] = service
            return f"{service}, with {star}" if star else None
    if original and doc:                             # What's on Netflix says it's Netflix's
        if original in TRUE_CRIME_SERVICES and true_crime(f):
            return f"{original} true-crime documentary"
        if auto_doc(f, original) or big_service_doc(f, original):
            return f"{original} documentary"
        f["_pickup"] = f"{original} documentary ({f.get('_fame') or 'not famous'}); {DOC_RULE}"
        f["_service"] = original
        return None
    return None


VOD_KNOWN_FILMS = int(os.environ.get("VOD_KNOWN_FILMS", "3"))      # a "known actor": in this many films or shows
VOD_KNOWN_VOTES = int(os.environ.get("VOD_KNOWN_VOTES", "1000"))   # with this many TMDB votes each
KNOWN_ACTORS = {}                                                  # TMDB person id -> how many such films/shows


TRUE_CRIME_SERVICES = set()   # (owner, 9 Dec: none now; was Netflix) whose true-crime docs go in on day one with no other test (owner: Hulu's and
#   Max's are often filler, The Well). Elsewhere a true-crime doc needs critic reviews (or vod_add).


def host_led(f):
    """A podcast or comedy personality show dressed as true crime, not a documentary about a case (My Favorite
    Murder: two podcasters on tour, keyword "podcaster"): about a podcast or a live tour, or billed as comedy.
    Being hosted alone doesn't count: Dateline-style case specials have a host too."""
    kw = (f.get("keywords") or {})
    words = " ".join(k.get("name", "") for k in (kw.get("keywords") or kw.get("results") or [])).lower()
    return bool(re.search(r"podcast|stand-up|live tour", words)
                or re.search(r"\bpodcast\b|\bon tour\b|\blive tour\b", f.get("overview") or "", re.I)
                or 35 in [g.get("id") for g in f.get("genres") or []])


def true_crime(f):
    """A true-crime documentary: TMDB's Crime genre or a crime keyword (murder, serial killer, true crime...).
    Never a host-led personality show (host_led): those are treated like any other doc."""
    if host_led(f):
        return False
    if 80 in [g.get("id") for g in f.get("genres") or []]:
        return True
    words = " ".join(k.get("name", "") for k in (f.get("keywords") or {}).get("keywords") or []).lower()
    if re.search(r"\bmurders?\b|\bkillers?\b|\bkilling\b|\bhomicide\b|\btrue crime\b|\bdateline\b", f.get("title") or "", re.I):
        return True                                   # the title says so (Murder Case, The Jigsaw Puzzle Murder)
    return bool(re.search(r"true crime|murder|serial killer|homicide|kidnapping|cold case|con artist|fraud|"
                          r"scam|cult\b|heist|missing person|disappearance|crime", words))


DOC_SERVICES = {"Netflix", "Disney+", "Prime Video", "Apple TV+"}   # their docs about or by a FAMOUS person: day one
#   (owner, 9 Dec: Russell Brand, Rob Lowe, Tyson Fury, Louis Theroux: Inside the Manosphere. Famous = the person
#   named in the title, or the doc's director/creator, has a Wikipedia article in VOD_FAME_WIKIS+ languages
#   (Wikidata; checked 9 Dec: Melania Trump 113, Stephen Curry 74, Rob Lowe 51, Russell Brand 45, Richard Avedon 34,
#   Louis Theroux 21 | Darius Rucker 14, Joe Berlinger 11, Liz Garbus 11, Spencer Matthews 3). Named-after alone let in small ones: Darius Rucker: They Called Me Hootie, Breaking Spencer Matthews)
VOD_FAME_WIKIS = int(os.environ.get("VOD_FAME_WIKIS", "0"))    # Wikipedia languages with an article on the person;
#   0 = the famous-person rule is OFF (owner, 10 Dec: Timberlake (Apple TV+, Justin Timberlake 97 Wikipedias) isn't
#   really popular; docs only with 1,000+ Trakt lists by release day, the ones the owner wants by vod_add. Trakt
#   can't tell the "big" ones apart: on 10 Dec Timberlake had 206 lists, Russell Brand: Open Secret 179, Rob Lowe:
#   The Outsider 148, Tyson Fury 57, while The Murder of JonBenet Ramsey had 1,404)
FAME = {}                         # Wikidata id -> number of Wikipedias (cache.json: VOD_FAME; fame hardly changes)
VOD_FAME = "__vod_fame__"
#   (owner, 9 Dec: only the big documentaries, like Tyson Fury. Before release nothing else sets them apart: Tyson Fury
#   had 57 Trakt lists and no critic reviews, The Symphony of Dance 56. What the big ones share is a famous person
#   named in the title: Tyson Fury, Rob Lowe: The Outsider, Russell Brand: Open Secret, MELANIA the Series, The
#   Murder of JonBenet Ramsey, The Trials of Karen Read, Portrait of an Artist: Stephen Curry)
DOC_RULE = (("a documentary goes in on day one from Netflix, Disney+, Prime Video or Apple TV+ if it's about or by a "
             "famous person; otherwise only with 1,000+ Trakt lists before release, or by vod_add") if VOD_FAME_WIKIS > 0
            else "a documentary goes in on day one if it's on Netflix and on 50+ Trakt lists; otherwise only with "
                 "1,000+ Trakt lists by its release day, or by vod_add")


def named_subject(f):
    """The name of the person the documentary's title is named after (see named_person), or None."""
    a = named_person(f)
    return a.get("name") if a else None


def named_person(f):
    """The first person named_people finds, or None."""
    return next(iter(named_people(f)), None)


def named_people(f):
    """The people (TMDB cast entries) in the documentary's own cast whom its title names: their full name in the
    title, their surname (4+ letters), or their first name opening it (MELANIA the Series). All of them: in Tyson
    Fury, Paris Fury is billed first."""
    out = []
    title = f.get("title") or f.get("name") or ""
    words = re.findall(r"[^\W\d_]+", title.lower())
    for a in ((f.get("credits") or {}).get("cast") or [])[:15]:
        parts = re.findall(r"[^\W\d_]+", (a.get("name") or "").lower())
        if len(parts) < 2:
            continue
        full = " ".join(parts)
        if f" {full} " in f" {' '.join(words)} " or (len(parts[-1]) >= 4 and parts[-1] in words) or (len(parts[0]) >= 4 and words and words[0] == parts[0]):
            out.append(a)
    return out


def wiki_languages(person_id, name=None):
    """In how many languages Wikipedia has an article on this TMDB person (Wikidata; TMDB gives the Wikidata id, so
    no name search). None if unknown or Wikidata can't be read now (looked up again next night, until release)."""
    ext = (tmdb(f"person/{person_id}/external_ids") or {}) if person_id else {}
    q = ext.get("wikidata_id") or ""
    if not re.fullmatch(r"Q\d+", q) and re.fullmatch(r"nm\d+", ext.get("imdb_id") or ""):
        if ext["imdb_id"] in FAME:                  # no Wikidata id on TMDB (Tyson Fury): find it by the IMDb id
            q = FAME[ext["imdb_id"]]
        else:
            try:
                r = requests.get("https://www.wikidata.org/w/api.php", timeout=20, headers={"User-Agent": "release-lists/1.0"},
                                 params={"action": "query", "list": "search", "format": "json", "srlimit": 1,
                                         "srsearch": f"haswbstatement:P345={ext['imdb_id']}"})
                q = (((r.json().get("query") or {}).get("search") or [{}])[0]).get("title") or ""
            except Exception:
                return None
            if re.fullmatch(r"Q\d+", q):
                FAME[ext["imdb_id"]] = q
    if not re.fullmatch(r"Q\d+", q) and name:     # nothing linked at all (Tyson Fury, Karen Read): Wikidata's own
        key = "name:" + name.lower()               # search, taking only an exact match of the name
        if key in FAME:
            q = FAME[key]
        else:
            try:
                r = requests.get("https://www.wikidata.org/w/api.php", timeout=20, headers={"User-Agent": "release-lists/1.0"},
                                 params={"action": "wbsearchentities", "search": name, "language": "en", "type": "item",
                                         "limit": 1, "format": "json"})
                hit = ((r.json().get("search") or [{}])[0])
                q = hit.get("id") or "" if (hit.get("label") or "").lower() == name.lower() else ""
            except Exception:
                return None
            FAME[key] = q
    if not re.fullmatch(r"Q\d+", q):
        return None
    if q in FAME:
        return FAME[q]
    try:
        r = requests.get("https://www.wikidata.org/w/api.php", timeout=20, headers={"User-Agent": "release-lists/1.0"},
                         params={"action": "wbgetentities", "ids": q, "props": "sitelinks", "format": "json"})
        links = ((r.json().get("entities") or {}).get(q) or {}).get("sitelinks") or {}
    except Exception:
        return None
    n = sum(1 for k in links if re.fullmatch(r"[a-z_]+wiki", k) and k not in
            ("commonswiki", "specieswiki", "wikidatawiki", "metawiki", "mediawikiwiki", "sourceswiki"))
    FAME[q] = n
    return n


def famous_doc_person(f):
    """(name, languages) of the best-known person this documentary is about (named in its title) or by (its
    director, or a series' creator), or (None, best) when nobody has VOD_FAME_WIKIS+ Wikipedias. Owner, 9 Dec:
    Louis Theroux: Inside the Manosphere (HSTikkyTokky), Russell Brand: Open Secret, Rob Lowe, Tyson Fury."""
    people = named_people(f)[:4]
    if not people:                 # no cast on TMDB yet (before release: Timberlake, Jean-Michel Basquiat): look up
        name = re.split(r"[:(|]| [-–—] ", f.get("title") or f.get("name") or "")[0].strip()   # the name in the title
        if name:
            found = (tmdb("search/person", query=name) or {}).get("results") or []
            key = " ".join(re.findall(r"[^\W\d_]+", name.lower()))
            people = [p for p in found[:3] if (n := " ".join(re.findall(r"[^\W\d_]+", (p.get("name") or "").lower())))
                      and (n == key or f" {n} " in f" {key} " or (" " not in key and n.endswith(" " + key)))][:2]
            #   (full name in the title, or the title is just their surname: never a word that is also a surname,
            #   like Courtney Love for "Love Hurts")
    title_people = list(people)                 # named in the title: may be found on Wikidata by their name
    people = people + [c for c in ((f.get("credits") or {}).get("crew") or []) if c.get("job") == "Director"][:2]
    people += (f.get("created_by") or [])[:2]
    best = (None, 0)
    for p in [p for p in people if p and p.get("id")]:
        n = wiki_languages(p["id"], p.get("name") if any(p is t for t in title_people) else None) or 0
        if n >= VOD_FAME_WIKIS:
            return p.get("name"), n
        best = max(best, (p.get("name"), n), key=lambda x: x[1])
    return None, best


NETFLIX_DOC_TRAKT = int(os.environ.get("NETFLIX_DOC_TRAKT", "50"))   # ...and a Netflix doc needs this many Trakt
#   lists by its release day (owner, 11 Dec; 0 = no bar); vod_add still lets one in
DOC_AUTO_SERVICES = {x.strip() for x in os.environ.get("DOC_AUTO_SERVICES", "Netflix").split(",") if x.strip()}
#   (owner, 10 Dec: "Netflix docs can auto enter") their documentaries, films and series, made by them or only
#   streaming there, go in on day one with no other test; not a podcast, live-tour or comedy show (host_led)


def auto_doc(f, service):
    """A documentary on a service whose docs all go in on day one (DOC_AUTO_SERVICES: Netflix)."""
    return service in DOC_AUTO_SERVICES and not host_led(f)


def big_service_doc(f, service):
    """A big service's documentary about or by a famous person (DOC_SERVICES, famous_doc_person): day one, no votes.
    Not a podcast, live-tour or comedy personality show (host_led: My Favorite Murder, OOBAH on Max)."""
    if VOD_FAME_WIKIS <= 0 or service not in DOC_SERVICES or host_led(f):
        return False
    who, n = famous_doc_person(f)
    f["_fame"] = f"{who}, Wikipedia in {n} languages" if who else (
        f"best-known person: {n[0]}, Wikipedia in {n[1]} languages" if n and n[0] else "nobody famous named or making it")
    return bool(who)


SELF_ROLE = re.compile(r"\b(self|himself|herself|themselves|narrator|host)\b", re.I)
NOT_ACTING = {99, 10763, 10764, 10767}     # documentary, news, reality, talk: not acting work
# Appearing as yourself (a documentary, a talk show) doesn't make you a known ACTOR, and neither do bit parts:
# KILL/SAVE's lead Eric Goode was "Mr. Brambang" in The Platform, "Bridge Jump Man" in Foundation and
# "Executive #5" in The Vault, which let that low-budget Prime Video pickup in.
KNOWN_TOP_BILLED = int(os.environ.get("KNOWN_TOP_BILLED", "10"))   # a film counts if billed in its top 10
KNOWN_EPISODES = int(os.environ.get("KNOWN_EPISODES", "3"))         # a show counts if in 3+ episodes


def real_role(w):
    """A proper part, not a walk-on: a film billed in its top KNOWN_TOP_BILLED, or a show in KNOWN_EPISODES+
    episodes (TMDB leaves these out sometimes: then it counts)."""
    if w.get("media_type") == "tv":
        n = w.get("episode_count")
        return n is None or n >= KNOWN_EPISODES
    o = w.get("order")
    return o is None or o < KNOWN_TOP_BILLED


def known_actor(f, top=3, need=None):
    """(the first of the film's top-billed actors who is well known, or None; "name (n)" of the best-known lead).
    Well known: in VOD_KNOWN_FILMS+ films or TV shows with VOD_KNOWN_VOTES+ TMDB votes each (TV counts:
    Charlie Gillespie, Julie and the Phantoms)."""
    best, star = (None, -1), None
    for a in ((f.get("credits") or {}).get("cast") or [])[:top]:
        pid = a.get("id")
        if pid not in KNOWN_ACTORS:
            work = (tmdb(f"person/{pid}/combined_credits") or {}).get("cast") or []
            KNOWN_ACTORS[pid] = len({(w.get("media_type"), w.get("id")) for w in work
                                     if (w.get("vote_count") or 0) >= VOD_KNOWN_VOTES
                                     and not SELF_ROLE.search(w.get("character") or "")
                                     and not NOT_ACTING & set(w.get("genre_ids") or [])
                                     and real_role(w)})
        if KNOWN_ACTORS[pid] > best[1]:
            best = (a.get("name") or "?", KNOWN_ACTORS[pid])
        if not star and KNOWN_ACTORS[pid] >= (need or VOD_KNOWN_FILMS):
            star = a.get("name") or "a known actor"
    return star, (f"{best[0]} ({best[1]} well-known films/shows)" if best[0] else "no cast listed")


def studio_film(f, day):
    """The major studio that made this straight-to-VOD film (no cinema release before it came home; feature
    length; not a documentary or stand-up special), or None."""
    if any(r.get("type") in (2, 3) and (r.get("release_date") or "9")[:10] < day
           for c in (f.get("release_dates") or {}).get("results") or [] for r in c.get("release_dates") or []):
        return None
    if 99 in [g.get("id") for g in f.get("genres") or []] or (f.get("runtime") and f["runtime"] < VOD_MIN_MINUTES):
        return None
    words = " ".join(k.get("name", "") for k in (f.get("keywords") or {}).get("keywords") or []).lower()
    if "stand-up" in words or "stand up comedy" in words:
        return None
    names = [c.get("name", "").strip() for c in f.get("production_companies") or []]
    for studio, pattern in VOD_MAJOR_STUDIOS:
        if any(re.match(pattern, n, re.I) for n in names if n):
            return studio
    return None


_IMDB_FILE = []


def imdb_votes(ids):
    """IMDb vote counts for these IMDb ids, from IMDb's public ratings file (updated daily). Raises if unreadable."""
    if not _IMDB_FILE:                       # read once a run (films and TV both ask)
        r = requests.get(IMDB_RATINGS_URL, timeout=180)
        r.raise_for_status()
        _IMDB_FILE.append(gzip.decompress(r.content).decode("utf-8"))
    ids, out = set(ids), {}
    for line in _IMDB_FILE[0].splitlines():
        k = line.split("\t", 1)[0]
        if k in ids:
            parts = line.split("\t")
            out[k] = int(parts[2])
            IMDB_RATING[k] = float(parts[1])
    return out


def parse_dvdsreleasedates(page):
    """DVDsReleaseDates' digital releases page: a date heading per week, then a cell per film. [(day, title, None)]"""
    out, day = [], None
    for m in re.finditer(r"class='reldate[^']*'>(?:<a[^>]*></a>)?\s*(?:[A-Za-z]+day\s+)?([A-Za-z]+ \d{1,2}, \d{4})"
                         r"|class='dvdcell'><a href='/movies/\d+/[^']*'><img class='movieimg' alt='([^']*)'", page):
        if m.group(1):
            try:
                day = dt.datetime.strptime(m.group(1), "%B %d, %Y").date()
            except ValueError:
                day = None
        elif day:
            t = re.sub(r"\s+(DVD|Blu-ray|Digital)?\s*Release Date$", "", html.unescape(m.group(2))).strip()
            if t:
                out.append((day, t, None))
    return out


def parse_rt_at_home(page):
    """Rotten Tomatoes 'movies at home, newest': each tile has the film's name and 'Streaming Dec 11, 2026'."""
    out = []
    for block in page.split("<media-info-tile")[1:]:
        t = re.search(r'media-title="([^"]+)"', block)
        d = re.search(r"Streaming\s+([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (\d{4})", block)
        if t and d:
            try:
                out.append((dt.datetime.strptime(" ".join(d.groups()), "%b %d %Y").date(), html.unescape(t.group(1)), None))
            except ValueError:
                pass
    return out


def parse_whats_on_netflix(page):
    """What's on Netflix 'coming soon': a section per day (data-release-day="2026-12-13"), a card per title with
    data-release-kind (movie / series), data-release-origin (original / licensed) and data-release-title.
    [(day, title, None, is_original)] for films only."""
    out, day = [], None
    for m in re.finditer(r'data-release-day="(\d{4}-\d\d-\d\d)"|<article[^>]*won-upcoming__card[^>]*>', page):
        if m.group(1):
            day = dt.date.fromisoformat(m.group(1))
            continue
        tag = m.group(0)
        attr = dict(re.findall(r'data-release-(\w+)="([^"]*)"', tag))
        if day and attr.get("kind") == "movie" and attr.get("title"):
            out.append((day, html.unescape(attr["title"]), None, attr.get("origin") == "original"))
    return out


def vod_sites(start, today):
    """Release-date sites for VOD (every one is tried; one being down never stops the others).
    Returns {site name: [(day, title, year or None)]} for films in the window."""
    def dvdsrd():
        got = []
        for y, m in each_month(start, today):
            for url in (f"https://www.dvdsreleasedates.com/digital-releases/{y}/{m}/",
                        "https://www.dvdsreleasedates.com/digital-releases/"):
                code, page = fetch(url, BROWSER)
                got += parse_dvdsreleasedates(page if code == 200 else "")
                time.sleep(2)
        return got

    def won():
        code, page = fetch("https://www.whats-on-netflix.com/coming-soon/", BROWSER)
        got = parse_whats_on_netflix(page if code == 200 else "")
        WON_ORIGINALS.update((d, t.lower()) for d, t, _, orig in got if orig)
        return [(d, t, y) for d, t, y, _ in got]

    def rt():
        code, page = fetch("https://www.rottentomatoes.com/browse/movies_at_home/sort:newest?page=5", BROWSER)
        return parse_rt_at_home(page if code == 200 else "")

    out = {}
    for name, fn in (("blu-ray.com digital", lambda: bluray_digital(start, today)),
                     ("DVDsReleaseDates", dvdsrd), ("Rotten Tomatoes", rt), ("What's on Netflix", won)):
        try:
            got = fn()
        except Exception as e:
            print(f"  {name} failed:", e)
            got = []
        got = list(dict.fromkeys((d, t, y) for d, t, y in got if start <= d <= today))
        print(f"  {name}: {len(got)} films in the window")
        if not got:
            REPORT["notes"].append(f"VOD list: {name} gave nothing today.")
        out[name] = got
    return out


def vod_wanted(today, keep=(), keep_tv=()):
    """Every film that qualifies for the VOD list today, newest first. Raises if TMDB fails.
    A film goes in VOD_AHEAD_DAYS before its release date (the run the day before), so it's there when it drops."""
    run_day = today
    start = today - dt.timedelta(days=VOD_DAYS - 1)
    last = today + dt.timedelta(days=VOD_AHEAD_DAYS)           # the last release date taken this run
    today = max(last, today + dt.timedelta(days=VOD_UPCOMING_DAYS))   # checked up to here: the rest is "coming up"
    print(f"--- VOD: films first out to watch at home (any country, any service) from {start} to {today} (TMDB)...")
    ids, page, pages = [], 1, 1
    params = {"with_release_type": 4, "release_date.gte": start.isoformat(),
              "release_date.lte": today.isoformat(), "vote_count.gte": VOD_SCAN_VOTES,
              "sort_by": "primary_release_date.desc", "include_adult": "false"}
    if ENGLISH_ONLY:
        params["with_original_language"] = "en"
    passes = [params]
    for region in ("US", "GB"):          # streaming services' own films can have 0 votes on day one: found by service,
        for pid in streamer_ids():   # one service at a time (all at once overflowed the page limit),
            passes.append(dict(params, **{"vote_count.gte": 0, "watch_region": region, "with_watch_providers": pid,
                                          "with_watch_monetization_types": "flatrate|free|ads"}))   # Tubi: free
    passes.append(dict(params, **{"vote_count.gte": 0, "with_companies": VOD_STUDIO_IDS}))   # studios' straight-to-VOD
    if ENGLISH_ONLY:                     # well-known foreign-language cinema films (they need 10,000+ IMDb votes)
        passes.append({k: v for k, v in params.items() if k != "with_original_language"} | {"vote_count.gte": 100})
        for pid in ("8", "9", "350", "337"):   # the big services' non-English films (Troll on Netflix): in with
            passes.append({k: v for k, v in params.items() if k != "with_original_language"}   # 1,000+ Trakt lists
                          | {"vote_count.gte": 0, "watch_region": "US", "with_watch_providers": pid,
                             "with_watch_monetization_types": "flatrate"})
    for p in passes:
        page, pages = 1, 1
        while page <= min(pages, VOD_MAX_PAGES):
            data = tmdb("discover/movie", page=page, **p)
            pages = data.get("total_pages") or 1
            ids += [r["id"] for r in data.get("results") or [] if r.get("id") not in ids]
            page += 1
        if pages > VOD_MAX_PAGES:
            print(f"  VOD: a TMDB search had {pages} pages, only {VOD_MAX_PAGES} read: {p}")
            REPORT["notes"].append(f"VOD list: a TMDB search had more than {VOD_MAX_PAGES} pages; some films may be missed.")
    ids += [i for i in keep if i and i not in ids]   # films already in the list are always checked again: TMDB's
    #   searches don't return every film every time (On the Last Day of Christmas dropped out and came back)
    sites = {}                                   # TMDB id -> (earliest date a site gives, site name)

    def find(item):
        day, q, yr = item
        try:
            hit = search_kinds(q, yr, False, ["movie"])
        except Exception:
            return None
        return hit["tmdb"] if hit and hit.get("tmdb") else None

    originals = set()                            # TMDB ids a site says are a streaming service's own films
    WON_ORIGINALS.clear()
    for name, films in vod_sites(start, today).items():
        with ThreadPoolExecutor(max(1, TMDB_WORKERS)) as pool:
            for (day, t, _), mid in zip(films, pool.map(find, films)):
                if mid and (mid not in sites or day.isoformat() < sites[mid][0]):
                    sites[mid] = (day.isoformat(), name)
                if mid and name == "What's on Netflix" and (day, t.lower()) in WON_ORIGINALS:
                    originals.add(mid)
    ids += [i for i in sites if i not in ids]
    with ThreadPoolExecutor(max(1, TMDB_WORKERS)) as pool:
        got = list(pool.map(lambda i: vod_entry(i, start, today, sites.get(i), "Netflix" if i in originals else None), ids))
    votes = imdb_votes(e["imdb"] for e, _ in got if e.get("imdb"))
    for i, (e, why) in enumerate(got):
        e["votes"] = votes.get(e.get("imdb"), 0)
        if e.get("imdb") and (e.get("date") or "9") <= run_day.isoformat():   # out now: its votes on release day
            if e["imdb"] not in RELEASE_VOTES:                      # count, never later ones (no late entry, owner)
                first_seen_late = RELEASE_STRICT[0] and e["date"] < (run_day - dt.timedelta(days=2)).isoformat()
                RELEASE_VOTES[e["imdb"]] = -1 if first_seen_late else e["votes"]   # -1: only seen after release
            if e["imdb"] not in CRITIC_LISTED:
                e["release_votes"] = RELEASE_VOTES[e["imdb"]]
        if not why and e.get("streaming") in VOD_SMALL_SERVICES:
            got[i] = (e, f"no known lead ({e.get('pickup') or e['streaming'] + ' original'}; needs one in "
                         f"{VOD_SMALL_SERVICES[e['streaming']]}+ well-known films/shows)")
        elif not why and e.get("streaming"):
            e["where"] += (f"; streaming film ({e['streaming']}): no votes needed"
                           + (f" ({e['pickup']})" if e.get("pickup") and "documentary" in e["streaming"] else ""))
        elif not why and e.get("studio"):
            e["where"] += f"; {e['studio']} straight-to-VOD film: no votes needed"
        elif not why and e.get("foreign"):
            need = VOD_ASIAN_MIN_VOTES if e.get("asian") else VOD_FOREIGN_MIN_VOTES
            if e.get("release_votes", e["votes"]) < need:
                got[i] = (e, f"not English (cinema film, {release_votes_text(e)}, needs {need:,})")
            else:
                e["where"] += f"; not English ({e.get('lang')}), cinema film with {need:,}+ votes"
        elif not why and not ((e.get("kind") or "").startswith("Cinema") or e.get("streaming_after_limited")):
            #   votes are only for cinema films (a limited run counts, if not the service's own film):
            got[i] = (e, "straight to VOD, not a major studio's or a service's own film"   # no late entry (owner)
                         + (f" ({e['pickup']})" if e.get("pickup") else ""))
        elif not why and e.get("release_votes", e["votes"]) < VOD_IMDB_MIN_VOTES:
            got[i] = (e, f"not popular ({release_votes_text(e)}, needs {VOD_IMDB_MIN_VOTES:,}"
                         + (f"; {e['pickup']}" if e.get("pickup") else "") + ")")
    if VOD_TV:
        got += tv_season_entries(today, start, last, keep_tv)
    for i, (e, why) in enumerate(got):            # a Netflix documentary: day one only if people are waiting for it
        if (why is None and e.get("doc") and NETFLIX_DOC_TRAKT and e.get("imdb")
                and re.search(r"\bNetflix\b.*documentary", f'{e.get("streaming") or ""} {e.get("kind") or ""}')):
            n = trakt_lists(e, run_day)            # (owner, 11 Dec: Jean-Michel Basquiat, 33 lists, was trash;
            if n is not None and n < NETFLIX_DOC_TRAKT:    # the ones kept had 57-192)
                got[i] = (e, f"Netflix documentary on {n:,} Trakt lists by its release day, needs {NETFLIX_DOC_TRAKT}")
    for i, (e, why) in enumerate(got):            # a documentary critics reviewed before it came out at home
        if VOD_CRITIC_REVIEWS and why and e.get("doc") and e.get("imdb") and re.search(r"famous|documentary|straight to VOD|not popular", why):
            n = critic_reviews(e, run_day)
            if n is not None and n >= VOD_CRITIC_REVIEWS:
                e["where"] = (e.get("where") or "") + f"; documentary with {n} critic reviews (rules said: {why})"
                e["kind"] = e.get("kind") or "Streaming"
                got[i] = (e, None)
    for i, (e, why) in enumerate(got):            # people waiting for it: Trakt lists before its release day
        foreign = (why == "not English" and e.get("lang") not in SOUTH_ASIAN_LANGS and not e.get("anime")   # Troll
                   and (e.get("year") or 0) >= run_day.year - 1)   # (a new film: not an old one a service just added)
        doc = e.get("doc") and why and re.search(r"documentary|^straight to VOD|^not popular", why or "")
        #   (only docs left out by the doc rules: never an old one, a concert, a reality or a TV-channel show)
        if why and e.get("imdb") and (doc or foreign or re.search(r"known lead|documentary|famous|^straight to VOD", why)):
            plain = why.startswith("straight to VOD") and not re.search(r"known lead|documentary", why)
            n = trakt_lists(e, run_day)                # a plain straight-to-VOD film (indie, rent/buy): 500+
            need = (TRAKT_MIN_LISTS_DOC if e.get("doc") else TRAKT_MIN_LISTS_FOREIGN if foreign
                    else TRAKT_MIN_LISTS_VOD if plain else TRAKT_MIN_LISTS)
            if n is not None and n >= need:
                e["where"] = (e.get("where") or "") + f"; on {n:,} Trakt lists before release (rules said: {why})"
                e["kind"] = e.get("kind") or "Streaming"
                got[i] = (e, None)
    let_in, let_in_titles = vod_skip("vod_add"), vod_add_titles()
    for i, (e, why) in enumerate(got):                          # the owner's own picks (fixes.json vod_add)
        if why and (e.get("imdb") in let_in or _title_key(e.get("title")) in let_in_titles) and start.isoformat() <= (e.get("date") or "") <= today.isoformat():
            e["where"] = (e.get("where") or "") + f"; let in by you (fixes.json vod_add; rules said: {why})"
            e["kind"] = e.get("kind") or "Streaming"
            got[i] = (e, None)
    for i, (e, why) in enumerate(got):                        # last check, only for films that would go in:
        if not why and not e.get("tv"):                         # already out on disc (blu-ray.com)?
            disc = disc_before(e, start, today)
            if disc and disc < start.isoformat():
                got[i] = (e, f"already out at home before (on disc {disc}, blu-ray.com)")
    want, out = {}, Counter()
    REPORT["vod_out"], REPORT["vod_upcoming"], REPORT["vod_upcoming_out"] = [], [], []
    for entry, why in got:
        cinema_film = (entry.get("kind") or "").startswith("Cinema")   # a cinema film: the day before it's at home;
        entry_last = last if cinema_film else run_day   # streaming (films, TV, straight to VOD): on the day (owner, 9 Dec)
        if (entry.get("date") or "") > entry_last.isoformat():     # coming in the next days: shown, not added yet
            if not why or why.startswith("not popular"):
                need = ((VOD_ASIAN_MIN_VOTES if entry.get("asian") else VOD_FOREIGN_MIN_VOTES) if entry.get("foreign")
                        else VOD_IMDB_MIN_VOTES)
                REPORT["vod_upcoming"].append((entry["date"], entry.get("title", "?"), entry.get("kind") or "?",
                                               ("goes in the day before" if cinema_film else "goes in on the day")
                                               if not why else
                                               f"needs {need:,} IMDb votes by its release day, or it never goes in "
                                               f"({entry.get('votes') or 0:,} so far)"))
            else:                                              # coming, but it won't go in (the Simulation shows these)
                REPORT["vod_upcoming_out"].append((entry["date"], entry.get("title", "?"), entry.get("votes") or 0, why))
            continue
        if not why and entry["imdb"] not in want:
            want[entry["imdb"]] = entry
        elif why:
            out[re.sub(r" \(.*", "", why)] += 1
            REPORT["vod_out"].append((entry.get("date") or "", entry.get("title", "?"), entry.get("votes") or 0, why))
    REPORT["vod_out"].sort(reverse=True)
    REPORT["vod_upcoming"] = sorted(set(REPORT["vod_upcoming"]))
    print(f"  {len(ids)} films (TMDB + release-date sites), {len(want)} qualify")
    return sorted(want.values(), key=lambda e: e["date"], reverse=True), dict(out), start


VOD_CRITIC_REVIEWS = int(os.environ.get("VOD_CRITIC_REVIEWS", "0"))    # Rotten Tomatoes or Metacritic reviews
#   that let a doc in (was 10; 0 = off: owner, 9 Dec, docs only when popular on Trakt)
CRITICS = {}                    # IMDb id -> critic reviews, as first seen (kept in cache.json: VOD_CRITICS)
VOD_CRITICS = "__vod_critics__"
CRITIC_LISTED = set()           # IMDb ids in the VOD list before this run (checked once, even if out a while)


TRAKT_KEY = os.environ.get("TRAKT_CLIENT_ID", "")
TRAKT_MIN_LISTS = int(os.environ.get("TRAKT_MIN_LISTS", "300"))   # Trakt users' lists it was on before release
TRAKT_MIN_LISTS_FOREIGN = int(os.environ.get("TRAKT_MIN_LISTS_FOREIGN", "1000"))   # a non-English streaming film
#   (owner, 9 Dec: Troll, Troll 2 on Netflix; 5,848 and 2,358 lists today)
TRAKT_MIN_LISTS_DOC = int(os.environ.get("TRAKT_MIN_LISTS_DOC", "1000"))   # a documentary (owner, 9 Dec: 1000+)
TRAKT_MIN_LISTS_VOD = int(os.environ.get("TRAKT_MIN_LISTS_VOD", "500"))   # a plain straight-to-VOD film: no
#   cinema run, not a service's or major studio's (owner: 500, as some are shadow-dropped with little build-up)
RELEASE_STRICT = [False]        # True once a run has saved release-day votes before (not in simulations): a film
#   first seen more than 2 days after its release then never goes in (it would be a late entry)


def release_votes_text(e):
    rv = e.get("release_votes", e["votes"])
    return "first seen after its release day: no late entry" if rv < 0 else f"{rv:,} IMDb votes by release day"


RELEASE_VOTES = {}              # IMDb id -> IMDb votes on its release day (cache.json: VOD_RELEASE_VOTES): a cinema
VOD_RELEASE_VOTES = "__vod_release_votes__"   # film without 1,000 by then never goes in (owner: Mary Magnum, 9 Dec)
TRAKT = {}                      # IMDb id -> Trakt lists, as first seen (kept in cache.json: VOD_TRAKT)
VOD_TRAKT = "__vod_trakt__"


def trakt_lists(e, today):
    """How many Trakt users put this film or show on a list: people waiting for it (owner, 9 Dec). The 40 most
    anticipated new shows had 300+ before release (The Rookie: North 2,945, Rockford Files 1,376); small ones that
    slipped in had few (My Favorite Murder 36, The Well 55, KILL/SAVE 31). For titles that missed the other rules
    (no known lead, documentaries). Only looked at up to the release day (no late entry), or once for a title
    already in the list. One Trakt call each; None without a key."""
    imdb = e["imdb"]
    late = (e.get("date") or "") < (today - dt.timedelta(days=1)).isoformat()
    if imdb in TRAKT:
        if late:                                  # its count by the release day is final
            return TRAKT[imdb]
    elif late and imdb not in CRITIC_LISTED:
        return None
    if not TRAKT_KEY:
        return None
    try:
        r = requests.get(f"https://api.trakt.tv/{'shows' if e.get('type') == 'show' else 'movies'}/{imdb}/stats",
                         headers={"trakt-api-version": "2", "trakt-api-key": TRAKT_KEY}, timeout=20)
        n = r.json().get("lists") if r.status_code == 200 else None
    except Exception:
        n = None
    if not isinstance(n, int):
        return TRAKT.get(imdb)
    TRAKT[imdb] = max(n, TRAKT.get(imdb) or 0)   # before release it can still grow (1,000 for docs)
    return TRAKT[imdb]


def critic_reviews(e, today):
    """How many critics (Rotten Tomatoes or Metacritic, from MDBList) reviewed this documentary, or None.
    A good doc that isn't about someone famous (Give Me the Ball!, Avedon) has reviews from its cinema or festival
    run before it streams. Only looked at up to its release day (no late entry: reviews that come later don't
    count), or once for a doc already in the list. One MDBList call each."""
    imdb = e["imdb"]
    if imdb in CRITICS:
        if CRITICS[imdb] >= VOD_CRITIC_REVIEWS or (e.get("date") or "") < (today - dt.timedelta(days=1)).isoformat():
            return CRITICS[imdb]
    elif (e.get("date") or "") < (today - dt.timedelta(days=1)).isoformat() and imdb not in CRITIC_LISTED:
        return None                                        # out a while already: too late to count reviews now
    if MDB_KEY in ("", "simulated"):
        return None
    try:
        r = requests.get(f"{MDB}/imdb/{e.get('type') or 'movie'}/{imdb}", params={"apikey": MDB_KEY}, timeout=30)
        rows = r.json().get("ratings") or [] if r.status_code == 200 else None
    except Exception:
        rows = None
    if rows is None:
        return CRITICS.get(imdb)
    n = max([x.get("votes") or 0 for x in rows if x.get("source") in ("tomatoes", "metacritic")] or [0])
    CRITICS[imdb] = n
    return n


def mdb_knows(kind, imdb):
    """Does MDBList know this title yet? One MDBList call; no answer counts as no."""
    try:
        r = requests.get(f"{MDB}/imdb/{kind}/{imdb}", params={"apikey": MDB_KEY}, timeout=30)
        return r.status_code == 200 and isinstance(r.json(), dict) and not r.json().get("error") and bool(
            r.json().get("title") or r.json().get("ids"))
    except Exception:
        return False


def mdb_knows_tmdb(kind, tmdb):
    """Does MDBList know this title by its TMDB id? One MDBList call; no answer counts as no."""
    try:
        r = requests.get(f"{MDB}/tmdb/{kind}/{tmdb}", params={"apikey": MDB_KEY}, timeout=30)
        return r.status_code == 200 and isinstance(r.json(), dict) and bool(r.json().get("title"))
    except Exception:
        return False


def mdb_title(imdb):
    """MDBList's own (English) title for a film, or None: for the rare film TMDB has no English title for at all
    (a Disney+ doc about Spencer Matthews came back in Hebrew). One MDBList call."""
    try:
        r = requests.get(f"{MDB}/imdb/movie/{imdb}", params={"apikey": MDB_KEY}, timeout=30)
        t = r.json().get("title") if r.status_code == 200 else None
    except Exception:
        return None
    return t if isinstance(t, str) and re.search(r"[A-Za-z]", t) else None


def english_titles(want, hist):
    """A film still under a non-English title (no English one on TMDB) gets the one it had before, or MDBList's."""
    for e in want:
        if re.search(r"[A-Za-z]", re.sub(r"\(\d{4}\)$", "", e["title"])):
            continue
        old = (hist.get(e["imdb"]) or {}).get("title") or ""
        if re.search(r"[A-Za-z]", re.sub(r"\(\d{4}\)$", "", old)):
            e["title"] = old
        elif e.get("imdb") and (t := mdb_title(e["imdb"])):
            e["title"] = f"{t} ({e['year']})" if e.get("year") else t


# ---- TV (SIMULATION ONLY until the owner is happy: VOD_TV=1): a new series' first season, or a new season of a
# show, goes in on the season's premiere date, with the same rules as films (owner, 8 Dec):
#   a major service's own show: day one; a smaller service's: only with a known lead; a documentary series: a
#   famous subject or true crime; reality/game shows out; kids' shows only if big (Star Wars, Marvel...);
#   English only. Broadcast/cable networks' shows (ABC, NBC, FX...) aren't a service's own: left out.
VOD_TV = os.environ.get("VOD_TV", "0") == "1"
VOD_TV_NETWORKS = [   # TMDB network name -> service whose own show it is
    ("Netflix", r"^netflix"), ("Prime Video", r"^(amazon( prime video)?|prime video)$|^amazon freevee"),
    ("Apple TV+", r"^apple tv"), ("Disney+", r"^disney\+"), ("Max", r"^hbo( max)?$|^max$"),
    ("Hulu", r"^hulu"), ("Paramount+", r"^paramount\+"), ("Peacock", r"^peacock"),
    ("Sky", r"^sky( (atlantic|one|max|showcase|comedy|documentaries|crime|witness|history|nature|kids|arts|"
            r"uk|deutschland|italia|nordic))?$|^now$"),
    ("AMC+", r"^amc\+"), ("BritBox", r"^britbox"),
    ("BBC", r"^bbc( (one|two|three|four|scotland|wales|alba|iplayer))?$|^(u ?& ?|uktv )(alibi|dave|w|drama|gold|"
            r"eden|yesterday)$|^(alibi|dave|w|drama|gold)$"),   # BBC's own shows, and BBC-owned UKTV's: day one (owner)
    ("Channel 4", r"^(channel 4|e4|more4|4seven)$"),                     # Channel 4's too (owner)
    ("ITV", r"^itv ?(1|2|3|4|x|be|encore)?$|^stv$"),                    # ITV's too (owner)
    ("The Roku Channel", r"^(the )?roku"), ("Shudder", r"^shudder"),
    ("MUBI", r"^mubi"), ("Starz", r"^starz"), ("Tubi", r"^tubi"),
]
VOD_TV_NETWORK_IDS = "213|49|3186|2739|2552|1024|453|4330|3353|1063|214|318"   # Netflix, HBO, Max, Disney+,
#   Apple TV+, Prime Video, Hulu, Paramount+, Peacock, Sky Atlantic, Sky One, Starz (the rest are found by service)
KIDS_FRANCHISES = (r"star wars|marvel|spider-man|avengers|x-men|pixar|toy story|frozen|moana|lion king|"
                   r"jurassic|harry potter|pokemon|pokémon|lego|transformers|batman|superman|dc\b|bluey|"
                   r"shrek|kung fu panda|how to train your dragon|minions|despicable me|sonic|mario|minecraft")
BIG_FRANCHISES = (KIDS_FRANCHISES + r"|fallout|squid game|stranger things|the last of us|game of thrones|"
                  r"house of the dragon|the witcher|the boys|bridgerton|wednesday|yellowstone|walking dead|star trek|"
                  r"dune|mandalorian|lord of the rings|rings of power|avatar|money heist|beast games|mrbeast|"
                  r"the traitors|top gun|mission: impossible|john wick|fast (and|&) furious|love is blind|"
                  r"i.m a celebrity")
TV_SCAN_VOTES = int(os.environ.get("TV_SCAN_VOTES", "50"))      # TV channels' and non-English shows looked at
TV_CHANNEL_VOTES = int(os.environ.get("TV_CHANNEL_VOTES", "10000"))   # a channel show's new season: a big show
TV_KIDS_VOTES = 1000
TV_RETURNING_VOTES = int(os.environ.get("TV_RETURNING_VOTES", "10000"))   # a new season of a show: a big show only
TV_REALITY_VOTES = int(os.environ.get("TV_REALITY_VOTES", "20000"))     # a returning big-franchise reality show
TV_UK_REALITY_VOTES = int(os.environ.get("TV_UK_REALITY_VOTES", "10000"))  # ...on BBC, ITV or Channel 4
TV_UK_RETURNING_VOTES = int(os.environ.get("TV_UK_RETURNING_VOTES", "3000"))   # BBC, ITV, Channel 4: mostly UK
#   viewers, so fewer IMDb votes (owner: I, Jack Wright, 4,371)          # a kids' show not from a big franchise: a new season only if the show has this many


VOD_EXTRA_PROVIDERS = r"^britbox"   # services found by name in TMDB's provider list (their ids aren't fixed here)


def streamer_ids():
    """The streaming services searched one by one: the fixed ids, plus BritBox etc. looked up by name."""
    ids = VOD_STREAMER_IDS.split("|")
    for region in ("US", "GB"):
        try:
            got = (tmdb("watch/providers/movie", watch_region=region) or {}).get("results") or []
        except Exception:
            continue
        ids += [str(p["provider_id"]) for p in got if re.match(VOD_EXTRA_PROVIDERS, p.get("provider_name", ""), re.I)
                and str(p["provider_id"]) not in ids]
    return ids


def tv_season_entries(today, start, last, keep=()):
    """[(entry, why)] for TV seasons first out from `start` to `today` (incl. the days ahead)."""
    ids = []
    base = {"air_date.gte": start.isoformat(), "air_date.lte": today.isoformat(), "sort_by": "popularity.desc",
            "include_adult": "false"}
    if ENGLISH_ONLY:
        base["with_original_language"] = "en"
    passes = [dict(base, with_networks=VOD_TV_NETWORK_IDS)]
    for region in ("US", "GB"):
        for pid in streamer_ids():
            passes.append(dict(base, watch_region=region, with_watch_providers=pid,
                               with_watch_monetization_types="flatrate|free|ads"))
    passes.append({k: v for k, v in base.items() if k != "with_original_language"} | {"vote_count.gte": TV_SCAN_VOTES})
    #   ^ popular shows on any channel (BBC, ITV, NBC...) and in any language: only big ones go in (below)
    for p in passes:
        page, pages = 1, 1
        while page <= min(pages, VOD_MAX_PAGES):
            data = tmdb("discover/tv", page=page, **p)
            pages = data.get("total_pages") or 1
            ids += [r["id"] for r in data.get("results") or [] if r.get("id") not in ids]
            page += 1
    ids += [i for i in keep if i and i not in ids]   # shows already in the list are always checked again: TMDB's
    #   searches don't return every show every run (owner, 11 Dec: Who the Hell Is Hamish? dropped out)

    def one(tid):
        f = tmdb(f"tv/{tid}", append_to_response="external_ids,keywords,credits") or {}
        name = f.get("name") or str(tid)
        out = []
        seasons = [x for x in f.get("seasons") or [] if (x.get("season_number") or 0) >= 1]
        for season in sorted(seasons, key=lambda x: x["season_number"])[-1:]:   # only its newest season: TMDB
            #   sometimes dates old seasons wrongly (60 Minutes: six old seasons all "11 Nov 2026")
            n, day = season.get("season_number") or 0, (season.get("air_date") or "")[:10]
            if n < 1 or not day or not (start.isoformat() <= day <= today.isoformat()):
                continue
            out.append(tv_entry(f, name, n, day))
        return out

    got = []
    with ThreadPoolExecutor(max(1, TMDB_WORKERS)) as pool:
        for found in pool.map(one, ids):
            got += found
    for e, why in got:                 # a returning season: only a big show's (owner: not "small returnings"),
        if why is None and e.get("season", 1) > 1:     # whoever makes it; a brand-new series follows the rules above
            uk = e.get("service") in ("BBC", "ITV", "Channel 4")
            if e.get("reality"):          # a returning reality show: only the very biggest (owner)
                bar = TV_UK_REALITY_VOTES if uk else TV_REALITY_VOTES
            else:
                bar = TV_UK_RETURNING_VOTES if uk else TV_RETURNING_VOTES
            e["need_votes"] = max(e.get("need_votes") or 0, bar)
            e.setdefault("need_why", "returning show")
    need = [e for e, why in got if why is None and e.get("need_votes")]
    votes = imdb_votes(e["imdb"] for e in need) if need else {}
    for i, (e, why) in enumerate(got):
        if why is None and e.get("need_votes"):
            e["votes"] = votes.get(e["imdb"], 0)
            if e["votes"] < e["need_votes"]:
                got[i] = (e, f"{e['need_why']}: the show has {e['votes']:,} IMDb votes, needs {e['need_votes']:,}")
    return got


def tv_entry(f, name, n, day):
    """One new TV season -> (entry, why); why None if it goes in."""
    f = dict(f, title=name, keywords={"keywords": (f.get("keywords") or {}).get("results") or []})
    imdb = (f.get("external_ids") or {}).get("imdb_id")
    year = day[:4]
    e = {"type": "show", "imdb": imdb, "date": day, "tmdb": f.get("id"), "tv": True, "votes": 0, "season": n,
         "tmdb_votes": f.get("vote_count") or 0, "year": int(year), "lang": f.get("original_language"),
         "title": f"{name} ({year})" if n == 1 else f"{name} (Season {n})", "where": "TMDB season premiere"}
    nets = [x.get("name", "") for x in f.get("networks") or []]
    svc = next((sv for sv, pat in VOD_TV_NETWORKS if any(re.match(pat, x.strip(), re.I) for x in nets if x)), None)
    genres = [g.get("id") for g in f.get("genres") or []]
    e["service"] = svc
    e["reality"] = 10764 in genres
    what = "TV series" if n == 1 else f"TV season {n}"
    e["kind"] = f"{what} ({svc or ', '.join(nets) or '?'})"
    if not imdb:
        return e, "no IMDb id on TMDB"
    origin = set(f.get("origin_country") or [])
    foreign = ENGLISH_ONLY and f.get("original_language") != "en"
    if foreign and (f.get("original_language") in SOUTH_ASIAN_LANGS or origin & SOUTH_ASIAN_COUNTRIES):
        return e, f"not English ({f.get('original_language')}; South Asian shows are never added)"
    if f.get("original_language") == "ja" and 16 in genres:
        return e, "anime"
    if 10764 in genres and not (svc and svc not in VOD_SMALL_SERVICES and re.search(BIG_FRANCHISES, name, re.I)):
        return e, "reality / game show"          # (a big franchise's spin-off on a major service is let in, owner:
    #                                              Squid Game: The Challenge, Fallout's competition show)
    if 10767 in genres or 10763 in genres:
        return e, "talk / news show"
    if re.search(r"\bpodcast\b|\bparade\b|\bawards?\b|\bceremony\b|\bpageant\b|\btelethon\b|\bcountdown\b", name, re.I):
        return e, "not a series (an event, awards show or podcast)"
    if foreign:                  # a big non-English show only (Squid Game, Money Heist): a new season of a show
        if n == 1:               # with 10,000+ IMDb votes (from Asia 25,000), like non-English cinema films; a NEW
            if not svc or svc in VOD_SMALL_SERVICES:   # one (no votes yet): a major service's, with a known lead
                return e, f"not English ({f.get('original_language')}): a new series not from a major service"
            star, best = known_actor(f)
            return (e, None) if star else (e, f"not English ({f.get('original_language')}): new series without "
                                                f"a known lead ({best})")
        asian = origin & ASIAN_COUNTRIES
        e.update(need_votes=VOD_ASIAN_MIN_VOTES if asian else VOD_FOREIGN_MIN_VOTES,
                 need_why=f"not English ({f.get('original_language')})")
    if not svc:                  # a TV channel's show (BBC, ITV, Channel 4, NBC...): a big one only (owner)
        if 99 in genres or 10762 in genres:
            return e, f"not a streaming service's own show ({', '.join(nets) or 'no network on TMDB'})"
        if n > 1:
            e.update(need_votes=max(e.get("need_votes", 0), TV_CHANNEL_VOTES),
                     need_why=f"{', '.join(nets) or 'TV channel'} show")
            return e, None
        if foreign:
            return e, None
        star, best = known_actor(f)
        return (e, None) if star else (e, f"new {', '.join(nets) or 'TV channel'} series without a known lead ({best})")
    if 10762 in genres and not (re.search(KIDS_FRANCHISES, name, re.I) or (n > 1 and e["tmdb_votes"] >= TV_KIDS_VOTES)):
        return e, (f"kids' show, not a big one ({e['tmdb_votes']} TMDB votes; needs a big franchise"
                   + (f" or {TV_KIDS_VOTES:,}+ votes)" if n > 1 else ")"))
    if 99 in genres:
        e["doc"] = True
        if svc in TRUE_CRIME_SERVICES and true_crime(f):
            e["kind"] = f"{what} ({svc} true-crime documentary)"
            return e, None
        if auto_doc(f, svc) or big_service_doc(f, svc):
            e["kind"] = f"{what} ({svc} documentary)"
            return e, None
        return e, f"documentary series ({svc or 'TV'}; {f.get('_fame') or 'not famous'}; {DOC_RULE})"
    if svc in VOD_SMALL_SERVICES and n == 1:     # a returning season has votes: its vote bar decides (P-Valley)
        star, best = known_actor(f, need=VOD_SMALL_SERVICES[svc])
        return (e, None) if star else (e, f"no known lead ({svc} show; best-known lead: {best})")
    return e, None


def vod_skip(key="vod_skip"):
    """IMDb ids the owner keeps off the VOD list (fixes.json "vod_skip"), or lets in whatever the rules say
    ("vod_add"; still only while it's in the 30-day window). A broken file means none."""
    try:
        with open(FIXES_FILE, encoding="utf-8") as f:
            ids = json.load(f).get(key) or []
    except Exception:
        return set()
    return {i.strip() for i in ids if isinstance(i, str) and i.strip().startswith("tt")}


def _title_key(t):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\s*\(\d{4}\)$", "", str(t or "")).lower())


def vod_add_titles():
    """Titles in fixes.json "vod_add" (any entry not an IMDb id): for a film with no IMDb page yet (owner, 10 Dec:
    Time For Teletubbies, Sundance 2027). Matched on the title without its year, case and punctuation ignored."""
    try:
        with open(FIXES_FILE, encoding="utf-8") as f:
            ids = json.load(f).get("vod_add") or []
    except Exception:
        return set()
    return {_title_key(i) for i in ids if isinstance(i, str) and i.strip() and not i.strip().startswith("tt")}


def same_title(want, hist, listed, skip=()):
    """A title already in the list that TMDB now gives a new IMDb id or a new TMDB id (Garfield, 12 Dec: a new IMDb
    id MDBList didn't know made it drop out) keeps the id it is listed under: nothing is removed or re-added.
    Matched by TMDB id, or by the same title (without year) and the same date."""
    now = {e["imdb"] for e in want}
    for e in want:
        if e["imdb"] in hist or e["imdb"] in skip:
            continue
        old = next((i for i, h in hist.items() if i in listed and i not in now and bool(h.get("tv")) == bool(e.get("tv"))
                    and ((h.get("tmdb") and str(h.get("tmdb")) == str(e.get("tmdb")))
                         or (_title_key(h.get("title")) == _title_key(e.get("title")) and h.get("date") == e.get("date")))),
                   None)
        if old:
            print(f"  VOD: {e['title']} has a new id on TMDB ({e['imdb']}, TMDB {e.get('tmdb')}); kept as {old}")
            now.discard(e["imdb"])
            e["imdb"] = old
            now.add(old)


def update_vod(cache, today):
    """Builds and syncs the VOD list. Returns its summary row, or None when it's switched off."""
    if not VOD_LIST_NAME:
        return None
    before = {e["imdb"] for e in cache.get(SYNCED_VOD, [])}
    hist = cache.setdefault(VOD_HIST, {})
    DISC_MEMO.clear()
    DISC_MEMO.update(cache.get(VOD_DISCS) or {})
    cache.pop("__vod_famous__", None)          # the old Wikipedia memo (no longer used)
    CRITICS.clear()
    CRITICS.update({i: n for i, n in (cache.get(VOD_CRITICS) or {}).items() if isinstance(n, int)})
    CRITIC_LISTED.clear()
    CRITIC_LISTED.update(before)
    TRAKT.clear()
    TRAKT.update({i: n for i, n in (cache.get(VOD_TRAKT) or {}).items() if isinstance(n, int)})
    FAME.clear()
    FAME.update({q: n for q, n in (cache.get(VOD_FAME) or {}).items() if isinstance(n, (int, str))})
    RELEASE_STRICT[0] = VOD_RELEASE_VOTES in cache and MDB_KEY not in ("", "simulated")
    RELEASE_VOTES.clear()
    RELEASE_VOTES.update({i: n for i, n in (cache.get(VOD_RELEASE_VOTES) or {}).items() if isinstance(n, int)})
    try:
        recheck = {k: v for k, v in (cache.get(VOD_RECHECK) or {}).items()
                   if v.get("until", "") >= today.isoformat()}   # titles that dropped out: looked up again too
        cache[VOD_RECHECK] = recheck
        olds = list(hist.values()) + list(recheck.values())
        LISTED_DATES.clear()
        LISTED_DATES.update({str(h["tmdb"]): h["date"] for h in hist.values() if h.get("tmdb") and h.get("date")})
        LISTED_DATES.update({str(h["tmdb"]): h["date"] for h in recheck.values() if h.get("tmdb") and h.get("date")})
        want, out, start = vod_wanted(today, [h.get("tmdb") for h in olds if not h.get("tv")],
                                     [h.get("tmdb") for h in olds if h.get("tv")])
        cache[VOD_DISCS] = dict(DISC_MEMO)
        skip = vod_skip()
        same_title(want, hist, {e["imdb"] for e in cache.get(SYNCED_VOD, [])}, skip)
        if skip & {e["imdb"] for e in want}:
            print("  VOD: kept off by fixes.json (vod_skip):", sorted(skip & {e["imdb"] for e in want}))
        want = [e for e in want if e["imdb"] not in skip]
        # (owner, 12 Dec: "don't let this happen again") a title already in the list stays for its 30 days: it only
        # leaves by age or by vod_skip, never because a source changed (Hamish, Garfield, Digger all dropped out)
        listed = {e["imdb"] for e in cache.get(SYNCED_VOD, [])}
        have = {e["imdb"] for e in want}
        for i, h in hist.items():
            if (i in listed and i not in have and i not in skip and h.get("date", "") >= start.isoformat()
                    and (VOD_TV or not h.get("tv"))):          # (TV switched off: shows do leave)
                print(f"  VOD: {h.get('title')} no longer comes back from TMDB as it did; kept (already in the list)")
                want.append({"type": "show" if h.get("tv") else "movie", "imdb": i, "date": h["date"],
                             "title": h.get("title", i), "votes": h.get("votes", 0), "tmdb": h.get("tmdb"),
                             "tv": h.get("tv", False), "kind": h.get("kind") or "kept: already in the list"})
        want.sort(key=lambda e: e["date"], reverse=True)
        english_titles(want, hist)
        cache[VOD_CRITICS] = dict(list(CRITICS.items())[-2000:])   # the latest checks (a doc's count is fixed)
        cache[VOD_TRAKT] = dict(list(TRAKT.items())[-2000:])
        cache[VOD_RELEASE_VOTES] = dict(list(RELEASE_VOTES.items())[-3000:])
        cache[VOD_FAME] = dict(list(FAME.items())[-3000:])
    except Exception as e:
        print("  VOD: TMDB failed:", e)
        REPORT["notes"].append("VOD list: TMDB couldn't be read today, so the list was left as it is.")
        return ("VOD", VOD_LIST_NAME, "left as it is (TMDB failed)", [dict(hist[i], imdb=i) for i in before if i in hist], before, []), {}
    status = sync_list(cache, today, "VOD", VOD_LIST_NAME, os.environ.get("MDBLIST_VOD_LIST_ID"), want, SYNCED_VOD, False)
    if status == "missing":
        status = f"skipped: create a static list named '{VOD_LIST_NAME}' on mdblist.com to use it"
    unknown = cache.get(MDB_MISSING) or {}
    held = [e for e in want if f'{e["type"]}:{e["imdb"]}' in unknown]   # MDBList doesn't know them yet: not in
    want = [e for e in want if e not in held]                           # the list, so not reported as added
    for e in held:
        REPORT["notes"].append(f"VOD list: **{e['title']}** ({e['imdb']}) qualifies but isn't in the list yet: MDBList "
                               "doesn't know it. It goes in on the first run after MDBList adds it.")
    now = {e["imdb"] for e in want}
    gone = []
    for i in before - now:
        h = hist.get(i, {})
        why = ("kept off by you (fixes.json vod_skip)" if i in skip
               else f"older than {VOD_DAYS} days" if h.get("date", "9") < start.isoformat()
               else "no longer qualifies (TMDB's date, votes or details changed)")
        gone.append((h.get("date", ""), h.get("title", i), why))
        if why.startswith("no longer") and h.get("tmdb"):   # TMDB's search may just have missed it this run:
            cache.setdefault(VOD_RECHECK, {})[i] = {"tmdb": h["tmdb"], "tv": h.get("tv", False),   # it's looked
                "until": (today + dt.timedelta(days=VOD_DAYS)).isoformat(), "date": h.get("date")}                      # up again each run
    if status in ("changed", "same"):
        cache[VOD_HIST] = {e["imdb"]: {"date": e["date"], "title": e["title"], "votes": e["votes"], "tmdb": e.get("tmdb"),
                                     "tv": e.get("tv", False), "kind": e.get("kind")}
                           for e in want}
        save(cache)
    return ("VOD", VOD_LIST_NAME, status, want, before, sorted(gone, reverse=True)), out


def main():
    today = dt.date.fromisoformat(os.environ["TODAY"]) if os.environ.get("TODAY") else dt.date.today()
    THIS_YEAR[0] = today.year
    PACKAGED.clear()
    DISCS.clear()
    cutoff = today + dt.timedelta(days=LOOKAHEAD_DAYS - 1)   # today and tomorrow (LOOKAHEAD_DAYS 2)
    start = start_date(today)
    print("Today:", today, "| showing releases from", start, "up to:", cutoff)
    if os.environ.get("VOD_ONLY") == "1":                      # the short midday run: the VOD list only
        return main_vod_only(today, start, cutoff)

    cache = load(CACHE_FILE, {})
    for k, v in (cache.get(DISCS_KEY) or {}).items():          # 4K discs seen before (blu-ray.com may be down today)
        if isinstance(v, list):
            DISCS.setdefault(k, set()).update(x for x in v if isinstance(x, str))
    fixes, manual_adds = load_fixes(cache)
    overrides = {**fixes, **load(OVERRIDE_FILE, {})}
    found, total, unread = [], 0, []
    manual_titles = {t for _, t in manual_adds}
    ahead = cutoff                                   # what's on the lists: out by `cutoff`, anywhere in the world;
    cutoff = cutoff + dt.timedelta(days=WORLD_AHEAD_DAYS)   # so read the sources a bit further ahead (a US date after
    #   the window can be earlier abroad), then move each to its earliest date anywhere and cut at `ahead` (below)
    months = list(reversed(list(month_urls(start, cutoff))))   # newest month first
    # Past months hardly change, so most nights only the recent weeks and ahead are read (saves Actions minutes);
    # the whole window is read again once a week, on the 1st, or when nothing is saved for a month yet.
    full = (os.environ.get("FULL_READ") == "1" or today.day == 1
            or (cache.get(LAST_FULL_READ) or "") <= (today - dt.timedelta(days=FULL_READ_DAYS)).isoformat())
    recent = today - dt.timedelta(days=RECENT_READ_DAYS)
    read_from = start if full else max(start, dt.date(recent.year, recent.month, 1))
    if full:
        cache[LAST_FULL_READ] = today.isoformat()
        print("Reading every month this run (the weekly full read)")
    else:
        print(f"Reading from {read_from} on (past months are saved; the full read is weekly)")
    joblo = {}
    for year, month, url in months:                    # JoBlo is the main source: every month it's asked for
        if (year, month) < (read_from.year, read_from.month):
            joblo[url] = None                          # not read tonight: last read is used (below)
            continue
        print(url)
        joblo[url] = scrape_month(year, url)
        print("  ->", len(joblo[url]), "titles")
        time.sleep(1)
    print("Checking physicalmedia.news, blu-ray.com, releases.com and HD Report for popular releases JoBlo missed (4K, plus shows and big movies on regular Blu-ray)...")
    for name, fn, tags in (("physicalmedia.news", lambda: physicalmedia(start, cutoff), (PMN_TAG, PMN_BD_TAG)),
                           ("blu-ray.com", lambda: bluray_calendar(read_from, cutoff), (BLURAY_TAG, BD_TAG)),
                           ("releases.com", lambda: releases_calendar(read_from, cutoff), (RELEASES_TAG,)),
                           ("hd-report", lambda: hdreport(start, cutoff), (HDREPORT_TAG,))):
        try:
            got = fn()
        except Exception as e:
            print(f"  {name} failed:", e)
            got = []
        have = set()
        if name == "physicalmedia.news":         # it only lists upcoming releases: keep what it listed before
            seen = cache.setdefault(PMN_SEEN, {})
            for d, raw in got:
                seen[raw] = d.isoformat()
            for raw in [r for r, d in seen.items() if d < start.isoformat()]:
                del seen[raw]
            have = {raw for _, raw in got}
            kept = [(dt.date.fromisoformat(d), raw) for raw, d in seen.items() if raw not in have]
            if kept:
                print(f"  physicalmedia.news: {len(kept)} releases remembered from earlier runs")
            got = got + kept
        else:                                    # a release already out can't un-happen: keep each one this site
            past = cache.setdefault(PAST_SEEN, {}).setdefault(name, {})   # has listed, so a page that loads
            for d, raw in got:                                            # only partly doesn't drop it
                if d <= today:
                    past[raw] = d.isoformat()
            for raw in [r for r, d in past.items() if d < start.isoformat()]:
                del past[raw]
            have = {raw for _, raw in got}
            kept = [(dt.date.fromisoformat(d), raw) for raw, d in past.items() if raw not in have]
            if kept and got:
                print(f"  {name}: {len(kept)} past releases it listed before but not this time - kept")
            got = got + kept if got else got
        zero = cache.setdefault(SOURCE_ZERO, {})
        fresh = [x for x in got if x[1] in have]
        old_zero = zero.get(name) if isinstance(zero.get(name), dict) else {}
        zero[name] = {} if fresh else {"runs": old_zero.get("runs", 0) + 1, "since": old_zero.get("since", today.isoformat())}
        if zero[name].get("runs", 0) >= SOURCE_ALERT_RUNS:     # same wording every day, so the alert isn't re-sent daily
            (REPORT["notes"] if name in QUIET_SOURCES else REPORT["attention"]).append(f"{name} has given no releases since {zero[name]['since']} "
                                       f"({SOURCE_ALERT_RUNS}+ runs in a row). Its page may have changed or it may be "
                                       "blocking GitHub; the other sources are covering meanwhile.")
        if not got:                                    # site down today: keep what it gave last time
            got = [(dt.date.fromisoformat(v["date"]), k) for k, v in cache.items()   # used or not, at its own date
                   if k.startswith(tags) and isinstance(v, dict) and v.get("date")]
            if got:
                print(f"  {name}: nothing this time - keeping {len(got)} titles from the last run")
                REPORT["notes"].append(f"{name} couldn't be read today, so its titles from last time were used.")
        found += got
    # JoBlo lets some requests through and refuses others, so the months it refused get one more try now,
    # a few minutes later (the backups took that long). Same request, nothing else: its block isn't worked around.
    again = [(y, m, u) for y, m, u in months if joblo[u] == [] and (y, m) <= (today.year, today.month)]
    if again:
        print(f"JoBlo: trying the {len(again)} unread months once more...")
    for year, _, url in again:
        print(url)
        joblo[url] = scrape_month(year, url)
        print("  ->", len(joblo[url]), "titles")
        time.sleep(1)
    saved_months = cache.setdefault(JOBLO_MONTHS, {})
    for m in [m for m in saved_months if m < start.isoformat()[:7]]:
        del saved_months[m]
    for year, month, url in months:
        items = joblo[url]
        prefix = f"{year}-{month:02d}"
        if items is None:                       # not read tonight (past month): what was saved for it
            items = [(dt.date.fromisoformat(d), raw) for d, raw in saved_months.get(prefix, [])] or sorted(
                (dt.date.fromisoformat(v["date"]), k) for k, v in cache.items()
                if not k.startswith("__") and not is_extra(k) and k not in manual_titles
                and isinstance(v, dict) and str(v.get("date", "")).startswith(prefix))
            total += len(items)
            found += items
            continue
        if items:
            saved_months[prefix] = [[d.isoformat(), raw] for d, raw in items]
        else:
            if prefix in saved_months:          # exactly what this month listed (a title JoBlo lists in two
                old = [(dt.date.fromisoformat(d), raw) for d, raw in saved_months[prefix]]   # months keeps both)
            else:
                old = [(dt.date.fromisoformat(v["date"]), k) for k, v in cache.items()
                       if not k.startswith("__") and not is_extra(k) and k not in manual_titles
                       and isinstance(v, dict) and str(v.get("date", "")).startswith(prefix)]
            old.sort(key=lambda x: x[0])
            if old:
                print("  0 titles this time - keeping", len(old), "items already saved for this month")
                REPORT["notes"].append(f"JoBlo {prefix} couldn't be read today, so the titles saved last time were used.")
                items = old
            else:
                if (year, month) <= (today.year, today.month):     # an empty future month is normal
                    unread.append(prefix)
        total += len(items)
        found += items
    print("JoBlo:", total, "titles")
    if unread and total:          # JoBlo blocks GitHub much of the time: normal, the backups stand in
        REPORT["notes"].append("JoBlo couldn't be read for " + ", ".join(sorted(unread)) +
                               ", so the backup sources stood in for those months.")
    if total == 0:
        print("JoBlo gave nothing this time - carrying on with the backup sources.")
        since = cache.setdefault(JOBLO_DOWN, today.isoformat())
        days = (today - dt.date.fromisoformat(since)).days + 1
        msg = (f"JoBlo couldn't be read at all (day {days} in a row), so only the backup sources (physicalmedia.news, "
               "blu-ray.com, releases.com, HD Report) were used. JoBlo-only titles come back when JoBlo can be read.")
        if days >= JOBLO_ALERT_DAYS:
            REPORT["attention"].append(f"JoBlo hasn't been readable at all since {since} ({JOBLO_ALERT_DAYS}+ days). The "
                                       "backups are covering, but it may have changed its pages or blocked GitHub for good.")
        else:
            REPORT["notes"].append(msg)
    else:
        cache.pop(JOBLO_DOWN, None)

    try:
        found = earliest_anywhere(found, today, ahead, world_dates(today, cutoff))
    except Exception as e:
        print("  blu-ray.com's other countries couldn't be read:", e)
    cutoff = ahead
    found = [(d, t) for d, t in found if start <= d <= cutoff]
    PACKAGED.update(tuple(x) for x in cache.get(PACKAGED_KEY, []) if isinstance(x, list) and len(x) == 2)
    cache[PACKAGED_KEY] = sorted([d, t] for d, t in PACKAGED if d >= start.isoformat())
    if not found:
        sys.exit("Found 0 releases from every source - the lists were NOT changed. The next run tries again.")
    found += [(d, t) for d, t in manual_adds if start <= d <= cutoff]
    found.sort(key=lambda x: -x[0].toordinal())          # NEWEST FIRST (stable within a day)
    print(len(found), "releases dated up to", cutoff)
    errors = {"tmdb": 0}
    prefetch(found, cache, overrides, today)
    try:
        keys4k, imdbs4k = remember_4k(cache, today, start, found, [])
    except Exception as e:                                  # never let the 4K memory break a run
        print("  4K memory not updated:", e)
        keys4k, imdbs4k = set(cache.get(FOURK, {}).get("keys", [])), set(cache.get(FOURK, {}).get("imdb", []))
    cache[DISCS_KEY] = {k: sorted(v) for k, v in sorted(DISCS.items())}
    was = {}                                           # imdb -> (raw title, date, film name) before this run
    for k, v in cache.items():
        if not k.startswith("__") and isinstance(v, dict):
            for f in v.get("films") or [v]:
                if f.get("imdb"):
                    shown = f"{k} -> {f.get('matched')}" if v.get("films") else k   # as it was listed
                    if f["imdb"] not in was or (is_bd(was[f["imdb"]][0]) and not is_bd(k)):   # its 4K listing first
                        was[f["imdb"]] = (k, str(v.get("date", "")), shown)

    def resolve(d, raw):
        """Look a title up (saved matches first). Returns its entry with date d, or None if unusable."""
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
                        return None
                    if not entry:
                        print("  FIX FAILED:", repr(raw), "- check fixes.json")
                        REPORT["attention"].append(f"The fixes.json entry for **{raw}** found nothing on TMDB.")
                        return None
                    entry["ov"] = sig
                    print("  fixed:", repr(raw), "->", entry["matched"], entry.get("imdb", ""))
            else:
                entry = cache.get(raw)
                if is_extra(raw):                    # backup-source title: must be popular, no box sets
                    stale = isinstance(entry, dict) and (
                        (str(entry.get("unused", "")).startswith(("not popular", "no match", "box set whose", "box set with no"))
                         and entry.get("checked", "") < (today - dt.timedelta(days=9)).isoformat())
                        # left out for too few votes, but the bar has changed since (a setting, or a new year): look again
                        or missing_id(entry)
                        or (str(entry.get("unused", "")).startswith("not popular") and "type" in entry
                            and ("tmdb" not in entry or enough_votes(raw, entry, d))))   # (saved before 10 Dec:
                        #   no TMDB id for the day-one check: looked up once more)
                    if not isinstance(entry, dict) or entry.get("v") != MATCH_VERSION or stale:
                        title = extra_title(raw)
                        is_set = bool(box_info(title))
                        if is_set:                   # a box set: its films, newest 4K first, popular ones only
                            entry = None if is_bd(raw) else auto_set(title, d)
                            if entry and not entry.get("films"):
                                is_set = False       # "The Complete Collection" of a TV show: it's the show itself
                            elif entry:
                                entry["films"] = [f for f in entry["films"]
                                                  if enough_votes(raw, f, d) and not not_english(f)]
                        else:
                            entry = match(title)
                        if is_set and not entry:
                            entry = {"v": MATCH_VERSION, "checked": today.isoformat(),
                                     "unused": "box set on regular Blu-ray" if is_bd(raw)
                                     else "box set whose films couldn't be worked out"}
                        elif is_set and not entry["films"]:
                            entry = {"v": MATCH_VERSION, "unused": "box set with no popular films", "checked": today.isoformat()}
                        elif is_set:
                            print("  box set from", raw.split("]")[0][1:] + ":", repr(title), "->", entry["matched"])
                        elif not entry:
                            entry = {"v": MATCH_VERSION, "unused": "no match", "checked": today.isoformat()}
                        elif not_english(entry):
                            entry = {"v": MATCH_VERSION, "unused": f"not English ({entry.get('lang')})",
                                     "checked": today.isoformat(), "imdb": entry.get("imdb"), "type": entry.get("type")}
                        elif not enough_votes(raw, entry, d):
                            entry = {"v": MATCH_VERSION, "unused": f"not popular ({entry.get('votes', 0)} votes)",
                                     "checked": today.isoformat(), "votes": entry.get("votes", 0),
                                     "year": entry.get("year"), "type": entry.get("type"), "imdb": entry.get("imdb"),
                                     "tmdb": entry.get("tmdb"), "matched": entry.get("matched")}
                        elif is_bd(raw) and entry["type"] == "movie" and has_4k(entry):
                            entry = {"v": MATCH_VERSION, "unused": "already has a 4K release"}
                        else:
                            print("  extra from", raw.split("]")[0][1:] + ":", repr(title), "->", entry["matched"], entry["imdb"])
                        cache[raw] = entry
                    if entry.get("unused"):
                        entry["date"] = d.isoformat()    # kept with its real date, for a day the site is down
                        return None
                elif not isinstance(entry, dict) or entry.get("v") != MATCH_VERSION or recheck(entry, today):
                    if box_info(raw):                # a box set: never match it to a single film
                        entry = auto_set(raw, d)
                        if not entry:
                            entry = {"v": MATCH_VERSION, "unused": "box set", "checked": today.isoformat()}
                        else:
                            print("  box set:", repr(raw), "->", entry["matched"])
                    else:
                        entry = match(raw)
                        if not entry:
                            entry = {"v": MATCH_VERSION, "unused": "no match", "checked": today.isoformat()}
                        else:
                            print("  matched:", repr(raw), "->", entry["matched"], entry["imdb"])
                if entry.get("unused") == "box set":
                    print("  BOX SET needs adding to fixes.json:", repr(raw))
                    REPORT["attention"].append(f"Box set **{raw}**: its films couldn't be worked out. List them in fixes.json.")
                    cache[raw] = entry
                    return None
                if entry.get("unused") == "no match":
                    print("  UNMATCHED:", repr(raw), "(add it to fixes.json)")
                    REPORT["attention"].append(f"**{raw}** wasn't found on TMDB (probably a typo). Add it to fixes.json.")
                    cache[raw] = entry
                    return None
        except Exception as e:
            errors["tmdb"] += 1
            old = cache.get(raw)
            if isinstance(old, dict) and (old.get("imdb") or old.get("films")):
                print("  TMDB error for", repr(raw), e, "- using the match saved last time")
                entry = old
            else:
                print("  TMDB error for", repr(raw), e)
                REPORT["notes"].append(f"TMDB lookup failed for **{raw}** ({e}). It will be tried again next run.")
                return None
        if not isinstance(entry, dict) or entry.get("unused"):
            return None
        entry["date"] = d.isoformat()
        cache[raw] = entry
        return entry

    desired, seen, done, held, joblo_out = [], set(), set(), [], {}
    for d, raw in found:
        if raw in done:            # listed twice: keep the newest date
            continue
        done.add(raw)
        entry = resolve(d, raw)
        if not entry:
            continue
        if is_extra(raw):                              # decide after all JoBlo titles are known
            held.append((raw, entry))
            continue
        films = entry.get("films") or [entry]          # a box set adds every film in it
        for f in films:
            if f.get("anime"):
                print("  skipped anime:", f.get("matched"))
                continue
            title = raw if len(films) == 1 else f"{raw} -> {f['matched']}"
            if raw not in manual_titles and not_english(f):        # JoBlo too: English only...
                joblo_out[f["imdb"]] = f"not English ({f.get('lang')})"
                REPORT.setdefault("joblo_out", []).append((title, joblo_out[f["imdb"]]))
                continue
            need = min_votes(raw, f, entry["date"])
            if raw not in manual_titles and not enough_votes(raw, f, entry["date"]):   # ...and popular (300 new, 600 older)
                joblo_out[f["imdb"]] = f"not popular ({f.get('votes') or 0} votes, needs {need})"
                REPORT.setdefault("joblo_out", []).append((title, joblo_out[f["imdb"]]))
                continue
            if f["imdb"] not in seen:
                seen.add(f["imdb"])
                desired.append({"type": f["type"], "imdb": f["imdb"], "title": title, "date": entry["date"],
                                "votes": f.get("votes")})
            elif raw in manual_titles:                  # JoBlo lists it too: your own add wins (its date, and it is
                for e in desired:                       # never left out as a re-release: The Gentlemen)
                    if e["imdb"] == f["imdb"]:
                        e["title"], e["date"] = title, entry["date"]
    held.sort(key=lambda h: next((i for i, t in enumerate(EXTRA_TAGS) if h[0].startswith(t)), 0))   # source priority
    desired_bd, seen_bd, low, had4k = [], set(), {}, {}
    for raw, entry in held:                            # backup-source titles JoBlo doesn't have
        films = entry.get("films") or [entry]          # a box set adds each of its (popular) films
        for f in films:
            title = raw if len(films) == 1 else f"{raw} -> {f['matched']}"
            if f.get("anime"):
                print("  skipped anime:", f.get("matched"))
            elif f["imdb"] in seen:
                print("  already listed in 4K, ignoring copy from", raw.split("]")[0][1:] + ":", f.get("matched"))
            elif not enough_votes(raw, f, entry["date"]):     # 300 new, 600 older (or a new film's 5,000 IMDb)
                low[raw] = f["imdb"]
                REPORT.setdefault("low", []).append((title, f.get("votes") or 0, min_votes(raw, f, entry["date"])))
            elif is_bd(raw) and known_4k(raw, f, keys4k, imdbs4k):
                print("  has a 4K release, so not in the Blu-ray list:", f.get("matched"))
                had4k[raw] = f["imdb"]
            elif is_bd(raw):               # regular Blu-ray, no 4K: separate list
                if f["imdb"] not in seen_bd:
                    seen_bd.add(f["imdb"])
                    desired_bd.append({"type": f["type"], "imdb": f["imdb"], "title": title, "date": entry["date"],
                                       "votes": f.get("votes"), "raw": raw, "matched": f.get("matched"),
                                       "year": f.get("year")})
            else:
                seen.add(f["imdb"])
                desired.append({"type": f["type"], "imdb": f["imdb"], "title": title, "date": entry["date"],
                                "votes": f.get("votes")})
    desired.sort(key=lambda e: e["date"], reverse=True)  # newest first; box-set order kept within a day
    desired_bd.sort(key=lambda e: e["date"], reverse=True)

    # ---- 4K releases from before the window (blu-ray.com's calendar back to 2016), matched once and then from
    # saved lookups. Used by the first-time-only rule just below and by the all-time list.
    older, older_entries, arch_raws = [], [], set()
    if ARCHIVE_LIST_NAME or FIRST_4K_ONLY:
        older = sorted(((dt.date.fromisoformat(dd), raw) for raw, dd in cache.get(FOURK, {}).get("titles", {}).items()
                        if dd < start.isoformat()), key=lambda x: -x[0].toordinal())
        arch_raws = {raw for _, raw in older}
        report, errs = copy.deepcopy(REPORT), errors["tmdb"]
        if older:
            print(f"Checking {len(older)} older 4K releases (saved lookups make this quick after the first run)...")
            prefetch(older, cache, overrides, today)
        ARCHIVE_PASS[0] = True
        keep_dates = {raw: cache[raw]["date"] for _, raw in found      # a name listed now and years ago keeps
                      if isinstance(cache.get(raw), dict) and cache[raw].get("date")}   # today's date saved
        for dd, raw in older:
            entry = resolve(dd, raw)
            if entry:
                older_entries.append((dd, raw, dict(entry, date=dd.isoformat())))   # its own (old) date
        ARCHIVE_PASS[0] = False
        for raw, kd in keep_dates.items():
            if isinstance(cache.get(raw), dict):
                cache[raw]["date"] = kd
        failed = errors["tmdb"] - errs
        errors["tmdb"] = errs                          # older titles never hold back the 12-month lists
        REPORT.clear()
        REPORT.update(report)
        if failed:
            REPORT["notes"].append(f"TMDB lookups failed for {failed} older 4K titles; they are tried again next run.")

    # ---- Latest 4K: first-time 4K releases only. A film that was already out on 4K (a new Steelbook, a limited or
    # anniversary edition...) is left out; if its first 4K release is inside the window, it is listed at that date.
    # TV shows are exempt (a new season is new), and so are your own manual adds.
    reissue, first, dv_waiting = {}, {}, {}
    if FIRST_4K_ONLY:

        def note(imdb, date, title):
            if imdb and (imdb not in first or date < first[imdb][0]):
                first[imdb] = (date, title)
        for _, raw, entry in older_entries:
            for f in entry.get("films") or [entry]:
                if f.get("type") == "movie":
                    note(f.get("imdb"), entry["date"], raw)
        for dd, raw in older:                         # older 4K releases left out of the lists (not English, not
            v = cache.get(raw)                         # popular) still count: a box set of them isn't a first 4K
            if isinstance(v, dict) and v.get("unused") and v.get("imdb") and v.get("type") == "movie":
                note(v["imdb"], dd.isoformat(), raw)
        for d, raw in found:                          # every listing's own date: one site can list a film twice
            entry = cache.get(raw)                     # (first release, then a Steelbook) under the same name
            if (not is_bd(raw) and isinstance(entry, dict) and entry.get("unused") and entry.get("imdb")
                    and entry.get("type") == "movie"):
                note(entry["imdb"], d.isoformat(), raw)
            if is_bd(raw) or not isinstance(entry, dict) or entry.get("unused") or not entry.get("date"):
                continue
            films = entry.get("films") or [entry]
            for f in films:
                if f.get("type") == "movie":
                    note(f.get("imdb"), d.isoformat(), raw if len(films) == 1 else f"{raw} -> {f.get('matched')}")
        keep, budget, searches = [], [DV_MAX_PAGES], [DV_MAX_PAGES]   # pages for each check, per run
        for e in desired:
            fd = first.get(e["imdb"])
            if e["type"] != "movie" or e["title"] in manual_titles or not fd or fd[0] >= e["date"]:
                keep.append(e)
                continue
            upgrade = None
            if DV_UPGRADES and fd[0] < (dt.date.fromisoformat(e["date"]) - dt.timedelta(days=REISSUE_GRACE_DAYS)).isoformat():
                raw = e["title"].split(" -> ")[0]
                v = cache.get(raw) if isinstance(cache.get(raw), dict) else {}
                fkeys = {key4k(extra_title(raw) if is_extra(raw) else raw)} | {key4k(f["matched"], y) for f in (v.get("films") or [v])   # blu-ray.com's year
                                        if f.get("imdb") == e["imdb"] and f.get("matched")         # can be a year off
                                        for y in years_near(f.get("year"))}
                try:
                    upgrade = dv_upgrade(cache, e, fkeys - {""}, fd[0], budget)
                except Exception as ex:       # never let the Dolby Vision check break a run: left out, as before
                    print("  Dolby Vision check failed for", e["title"], ex)
            if not upgrade and RESTORATION_UPGRADES and fd[0] < (
                    dt.date.fromisoformat(e["date"]) - dt.timedelta(days=REISSUE_GRACE_DAYS)).isoformat():
                raw = e["title"].split(" -> ")[0]
                v = cache.get(raw) if isinstance(cache.get(raw), dict) else {}
                f = next((f for f in (v.get("films") or [v]) if f.get("imdb") == e["imdb"]), {})
                name = f.get("matched") or clean(extra_title(raw) if is_extra(raw) else raw)[0]
                name = re.sub(r"^\((?:fix|box set)[^)]*\)\s*", "", name)
                try:
                    got = new_restoration(cache, name, [y for y in years_near(f.get("year")) if y], e["date"], searches, today)
                except Exception as ex:       # never let this check break a run either
                    print("  restoration check failed for", e["title"], ex)
                    got = None
                if got and got[0]:
                    upgrade = f"has a new 4K restoration (first on 4K {fd[0]}; physicalmedia.news: \"{got[1]}\")"
            add_on = dt.date.fromisoformat(e["date"]) + dt.timedelta(days=DV_WAIT_DAYS)
            if upgrade and today < add_on:    # a real upgrade, but it goes in only a week after it's out
                REPORT.setdefault("upgrade", []).append((e["title"], f"{upgrade}; goes in on {add_on}"))
                REPORT["notes"].append(f"Re-release waiting: **{e['title']}** ({e['date']}) {upgrade}. "
                                       f"It goes in on {add_on}, a week after its release.")
                reissue[e["imdb"]] = fd[0]
                dv_waiting[e["imdb"]] = add_on.isoformat()   # and stays out of the all-time list meanwhile
                continue
            if upgrade:                       # a real upgrade: listed at its own (new) date
                e["upgrade"] = f"re-release: {upgrade}"
                keep.append(e)
                REPORT.setdefault("upgrade", []).append((e["title"], upgrade))
                REPORT["notes"].append(f"Re-release listed as a real upgrade: **{e['title']}** ({e['date']}) {upgrade}.")
            elif fd[0] >= start.isoformat():          # first 4K release is in the window: list it at that date
                e["date"], e["title"] = fd
                keep.append(e)
            elif fd[0] < (dt.date.fromisoformat(e["date"]) - dt.timedelta(days=REISSUE_GRACE_DAYS)).isoformat() and (
                    not NEW_EDITIONS or " -> " in e["title"] or PACKAGING_RE.search(e["title"])
                    or (e["date"], e["title"]) in PACKAGED):
                reissue[e["imdb"]] = fd[0]
                REPORT.setdefault("reissue", []).append((e["title"], fd[0]))
            else:          # dates a little apart (the same release), or a plain new 4K release of a single film
                keep.append(e)  # (often a new label's new scan): kept. Steelbooks and box-set repeats are left out
        desired[:] = keep
        desired.sort(key=lambda e: e["date"], reverse=True)

    # ---- the all-time 4K list: 4K releases from before the 12-month window only (no overlap with the 4K list):
    # titles that dropped off the end of the 4K list, plus older 4K releases from blu-ray.com's calendar back to 2016
    # under the same rules (English, 600+ votes, no anime). JoBlo is only read for the window.
    archive_wanted = []
    if ARCHIVE_LIST_NAME:
        # every title the 12-month 4K list has held is remembered; once it drops off the end of the window it moves
        # into the all-time list. The all-time list never holds what the 12-month list holds right now.
        hist = cache.setdefault(HIST4K, {})
        now_in = {e["imdb"] for e in desired}
        for k in [k for k, h in hist.items() if h["date"] >= start.isoformat() and k not in now_in]:
            del hist[k]               # left the 4K list before its time (wrong match fixed, skipped...): never moves in
        for e in desired:
            hist[e["imdb"]] = {"type": e["type"], "imdb": e["imdb"], "date": e["date"], "title": e["title"],
                               "votes": e.get("votes")}
        aged = sorted((h for h in hist.values() if h["date"] < start.isoformat()), key=lambda h: h["date"], reverse=True)
        # a plain new 4K release ages out at its first 4K date, the date it held before it was re-released
        aged = [dict(h, date=first[h["imdb"]][0], title=first[h["imdb"]][1])
                if h["imdb"] in first and first[h["imdb"]][0] < h["date"] else h for h in aged]
        aged.sort(key=lambda h: h["date"], reverse=True)
        archive_wanted = list(aged)
        seen_arch = {e["imdb"] for e in desired} | {e["imdb"] for e in aged} | set(dv_waiting)
        for _, raw, entry in reversed(older_entries):     # oldest first: a film goes in at its FIRST 4K release,
            #                                                  not a later Steelbook or box set of it
            films = entry.get("films") or [entry]
            for f in films:
                if (f.get("anime") or f["imdb"] in seen_arch or not_english(f)
                        or not enough_votes(raw, f, entry["date"])):
                    continue
                seen_arch.add(f["imdb"])
                archive_wanted.append({"type": f["type"], "imdb": f["imdb"], "date": entry["date"], "votes": f.get("votes"),
                                       "title": raw if len(films) == 1 else f"{raw} -> {f['matched']}"})
        archive_wanted.sort(key=lambda e: e["date"], reverse=True)     # newest first (same-day order kept)

    # ---- the Blu-ray (no 4K) list keeps its titles after they pass 12 months, until the title comes out on 4K
    # (then it's in a 4K list instead). A title that left it early (wrong match fixed, skipped...) doesn't stay.
    bd_got_4k = set()
    if BD_KEEP:
        bdh = cache.setdefault(BD_HIST, {})
        now_bd = {e["imdb"] for e in desired_bd}
        on_4k = set(imdbs4k) | {e["imdb"] for e in desired} | {e["imdb"] for e in archive_wanted}
        for _, raw in found:                            # every 4K title matched this run, listed or not
            v = cache.get(raw)
            if not is_bd(raw) and isinstance(v, dict) and not v.get("unused"):
                on_4k |= {f.get("imdb") for f in v.get("films") or [v] if f.get("imdb")}
        for k, h in list(bdh.items()):
            if k in on_4k or known_4k(h.get("raw", ""), h, keys4k, imdbs4k):
                bd_got_4k.add(k)
                del bdh[k]
            elif h["date"] >= start.isoformat() and k not in now_bd:
                del bdh[k]
        for e in desired_bd:
            bdh[e["imdb"]] = {x: e.get(x) for x in ("type", "imdb", "date", "title", "votes", "raw", "matched", "year")}
        desired_bd += [h for h in bdh.values() if h["date"] < start.isoformat() and h["imdb"] not in now_bd]
        desired_bd.sort(key=lambda e: e["date"], reverse=True)

    current = {raw for _, raw in found}
    try:
        remember_4k(cache, today, dt.date(*FIRST_4K_MONTH, 1), [], [(k, cache.get(k)) for k in current])
    except Exception as e:
        print("  4K memory not updated:", e)
    wanted = {"4K": {e["imdb"] for e in desired}, "Blu-ray (no 4K)": {e["imdb"] for e in desired_bd}}

    def why_removed(imdb, label):
        """Why a title that was in a list isn't any more."""
        other = "Blu-ray (no 4K)" if label == "4K" else "4K"
        if imdb in wanted[other]:
            return f"moved to the {other} list"
        if label != "4K" and (imdb in had4k.values() or imdb in bd_got_4k):
            return "has a 4K release"
        if imdb in joblo_out and imdb not in wanted["4K"]:
            return "JoBlo title, " + joblo_out[imdb]
        if label == "4K" and imdb in dv_waiting:
            return f"upgraded re-release (Dolby Vision or a new restoration): goes back in on {dv_waiting[imdb]}, a week after its release"
        if label == "4K" and imdb in reissue:
            return f"re-issue: it was first on 4K {reissue[imdb]}"
        if imdb in low.values():
            return "not enough TMDB votes (300 for new films, 600 for older ones)"
        if imdb not in was:
            return "no longer listed by any source"
        raw, date, _ = was[imdb]
        if raw not in current:
            if date and date < start.isoformat():
                return f"older than the {MONTHS_BACK}-month window"
            if date and date > cutoff.isoformat():
                return f"release date moved more than {LOOKAHEAD_DAYS} days ahead"
            return "no longer listed by its source"
        if isinstance(overrides.get(raw), dict) and overrides[raw].get("skip"):
            return "skipped in fixes.json"
        now = cache.get(raw)
        if isinstance(now, dict) and now.get("unused"):
            return now["unused"]
        if isinstance(now, dict) and imdb not in {f.get("imdb") for f in now.get("films") or [now]}:
            return "now matched to a different title (fixed match)"
        return "listed by another source or under another title"

    removed = {}
    for label, key in (("4K", SYNCED), ("Blu-ray (no 4K)", SYNCED_BD)):
        removed[label] = [(*was.get(e["imdb"], ("", "", e["imdb"]))[1:], why_removed(e["imdb"], label))
                          for e in cache.get(key, []) if e["imdb"] not in wanted[label]]
    for k in [k for k in cache if k not in current and k not in arch_raws and not k.startswith("__")]:   # forget titles that left the window (the all-time list keeps its own)
        del cache[k]
    prev_run = cache.get(LAST_RUN)
    cache[LAST_RUN] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    save(cache)
    skipped = Counter(re.sub(r" \(.*", "", cache[raw]["unused"]) for raw in current
                      if is_extra(raw) and isinstance(cache.get(raw), dict) and cache[raw].get("unused"))
    skipped["not popular"] += len(low)
    skipped["already has a 4K release"] += len(had4k)
    skipped.update("JoBlo title " + re.sub(r" \(.*", "", why) for why in joblo_out.values())
    skipped = {k: n for k, n in skipped.items() if n}
    if len(reissue) > len(dv_waiting):
        skipped["re-issue of an earlier 4K release (Latest 4K is first-time 4K only)"] = len(reissue) - len(dv_waiting)
    if dv_waiting:
        skipped["upgraded re-release (Dolby Vision or a new restoration), goes in a week after its release"] = len(dv_waiting)

    if errors["tmdb"] > MAX_TMDB_ERRORS:
        msg = (f"TMDB failed for {errors['tmdb']} titles (TMDB down, or the TMDB_API_KEY secret is wrong/expired). "
               "The MDBList lists were NOT changed, so nothing is lost. The next run tries again.")
        REPORT["attention"].insert(0, msg)
        if prev_run:                       # not done today: a backup time tries again (TMDB may be back by then)
            cache[LAST_RUN] = prev_run
        else:
            cache.pop(LAST_RUN, None)
        save(cache)
        write_summary(today, start, cutoff, [], skipped)
        sys.exit(msg)

    results, stopped = [], False
    for label, name, fixed_id, want, key, required in (
            ("4K", LIST_NAME, os.environ.get("MDBLIST_LIST_ID"), desired, SYNCED, True),
            ("Blu-ray (no 4K)", BD_LIST_NAME, os.environ.get("MDBLIST_BD_LIST_ID"), desired_bd, SYNCED_BD, False)):
        before = {e["imdb"] for e in cache.get(key, [])}
        status = "not run (stopped earlier)" if stopped else sync_list(cache, today, label, name, fixed_id, want, key, required)
        if status == "limit":
            stopped = True
            status = "stopped: MDBList refused a call - its daily limit, or MDBList was down (the next run carries on)"
        if status == "missing":
            status = f"skipped: create a static list named '{name}' on mdblist.com to use it"
        results.append((label, name, status, want, before, removed[label]))
    archive = None
    if ARCHIVE_LIST_NAME:
        if stopped:
            archive = ("not run (stopped earlier)", [], len(cache.get(SYNCED_ARCHIVE, [])))
        else:
            status, added = sync_archive(cache, today, ARCHIVE_LIST_NAME, None, archive_wanted, wanted["4K"])
            if status == "limit":
                stopped = True
                status = "stopped: MDBList refused a call - its daily limit, or MDBList was down (the next run carries on)"
            if status == "missing":
                status = f"skipped: create a static list named '{ARCHIVE_LIST_NAME}' on mdblist.com to use it"
            archive = (status, added, len(cache.get(SYNCED_ARCHIVE, [])))
    vod = None
    if VOD_LIST_NAME and VOD_LIVE and not stopped:
        vod, vod_out = update_vod(cache, today)
        if vod[2] == "limit":
            stopped = True
            vod = vod[:2] + ("stopped: MDBList refused a call - its daily limit, or MDBList was down (the next run carries on)",) + vod[3:]
        skipped.update({f"VOD: {k}": n for k, n in vod_out.items()})
    write_summary(today, start, cutoff, results + ([vod] if vod else []), skipped, archive)
    if stopped:
        sys.exit("MDBList add/remove failed - see the MDBList lines above. " + LIMIT_HELP)
    print("DONE")


def main_vod_only(today, start, cutoff):
    """The midday run: refreshes only the VOD list (catches films out since the night run). The disc lists are
    left alone."""
    if not (VOD_LIST_NAME and VOD_LIVE):
        print("VOD list isn't switched on (VOD_LIVE): nothing to do.")
        return
    cache = load(CACHE_FILE, {})
    vod, vod_out = update_vod(cache, today)
    if vod[2] in ("changed", "same") or vod[2].startswith("skipped"):   # done: the backup times needn't run
        cache[LAST_VOD_RUN] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    save(cache)
    if vod[2] == "limit":
        vod = vod[:2] + ("stopped: MDBList refused a call - its daily limit, or MDBList was down (the next run carries on)",) + vod[3:]
    # the midday run only reports problems: an all-clear from it mustn't close an issue the nightly run opened
    write_summary(today, start, cutoff, [vod], {f"VOD: {k}": n for k, n in vod_out.items()},
                  attention=bool(REPORT["attention"]))
    if "stopped" in vod[2]:
        sys.exit("MDBList add/remove failed - see the MDBList lines above. " + LIMIT_HELP)
    print("DONE")


def sync_list(cache, today, label, name, fixed_id, desired, key, required):
    """Make one MDBList list match `desired`, newest first. Returns 'same', 'changed', 'missing' or 'limit'."""
    keys = lambda L: [(e["type"], e["imdb"]) for e in L]
    synced = cache.get(key, [])
    # titles MDBList itself doesn't know yet (a brand-new show: its add comes back "not_found"; Alan's Universe,
    # 9 Dec): left out, and looked up on MDBList every run until it knows them (owner, 11 Dec: a week was too long, Garfield), instead of the list being rebuilt every run for one title
    missing = cache.setdefault(MDB_MISSING, {})
    BY_TMDB.update(cache.get(MDB_BY_TMDB) or {})
    tm = {f'{e["type"]}:{e["imdb"]}': e.get("tmdb") for e in desired if e.get("tmdb")}
    for k, t in tm.items():            # TMDB gave a title MDBList only knows by TMDB id a new IMDb id (Garfield,
        if k not in BY_TMDB and any(v == t and o.split(":")[0] == k.split(":")[0] for o, v in BY_TMDB.items()):
            for o in [o for o, v in BY_TMDB.items() if v == t and o not in tm]:
                del BY_TMDB[o]         # (its old IMDb id is dropped: the list is read back by TMDB id)
            BY_TMDB[k] = t             # 12 Dec): still sent by its TMDB id
            cache[MDB_BY_TMDB] = dict(BY_TMDB)

    def by_tmdb(k):        # MDBList doesn't know the IMDb id: does it know the TMDB id? (Garfield, Alan's Universe)
        if k in tm and mdb_knows_tmdb(k.split(":", 1)[0], tm[k]):
            BY_TMDB[k] = tm[k]
            cache[MDB_BY_TMDB] = dict(BY_TMDB)
            return True
        return False
    mine = {f'{e["type"]}:{e["imdb"]}' for e in desired}
    for k in [k for k in missing if k in mine or missing[k] < (today - dt.timedelta(days=MDB_MISSING_DAYS)).isoformat()]:
        # every left-out title of this list is looked up on MDBList each run (owner, 11 Dec: Garfield)
        if missing[k] < (today - dt.timedelta(days=MDB_MISSING_DAYS)).isoformat() or mdb_knows(*k.split(":", 1)) \
                or by_tmdb(k):
            del missing[k]
    suspect = cache.setdefault(MDB_SUSPECT, {})          # sent in an add MDBList answered partly "not_found"
    for k in [k for k, d in suspect.items() if d < (today - dt.timedelta(days=60)).isoformat()]:
        del suspect[k]
    mkey = lambda e: f'{e["type"]}:{e["imdb"]}'
    # titles out the same day keep the order they already have in the list: sites change the order of a day's
    # releases from one day to the next, and a new order alone would rebuild the whole list for nothing. A title
    # added later goes ABOVE the ones already in from its day (owner, 12 Dec: Queen at Sea under Garfield)
    pos = {(e["type"], e["imdb"]): i for i, e in enumerate(synced)}
    order = {id(e): pos.get((e["type"], e["imdb"]), i - len(desired)) for i, e in enumerate(desired)}
    # (owner, 15 Dec) a day that gets a new title is put in order of popularity, most popular first (IMDb votes,
    # then TMDB votes); a day with nothing new keeps its order, so growing votes alone never rebuild the list
    popular = cache.setdefault(POPULAR_ORDER, {})
    new_days = ({e["date"] for e in desired if (e["type"], e["imdb"]) not in pos} if popular.get(key)
                else {e["date"] for e in desired})           # (once, the first run: every day)
    popular[key] = True
    pop = lambda e: ((e.get("votes") or 0) + (e.get("tmdb_votes") or 0)) if e["date"] in new_days else 0
    desired.sort(key=lambda e: order[id(e)])
    desired.sort(key=lambda e: pop(e), reverse=True)
    desired.sort(key=lambda e: e["date"], reverse=True)
    desired = [e for e in desired if mkey(e) not in missing]
    checked = cache.setdefault(VERIFIED, {})
    due = checked.get(key, "") < (today - dt.timedelta(days=LIST_CHECK_DAYS)).isoformat()
    if not desired and not synced and (key in checked or not required):
        return "same"                                 # nothing to put in it and nothing was ever added
    if keys(desired) == keys(synced) and not due:
        print(f"{label} list is already up to date. Nothing to change.")
        return "same"
    if len(synced) >= 20 and len(desired) < len(synced) * (1 - MAX_SHRINK):
        msg = (f"The {label} list would drop from {len(synced)} to {len(desired)} titles in one go, which looks like "
               "a source failing rather than real changes, so it was left as it is. If the drop is real, run "
               "Actions → Update MDBList → Run workflow with \"Let a list shrink by more than half\" ticked.")
        print(msg)
        REPORT["attention"].append(msg)
        return "held back (sudden big drop)"
    print(f"--- {label} list: {name!r}")
    list_id = find_list_id(name, fixed_id, required)
    if not list_id:
        return "missing"
    live = mdb_list_items(list_id)
    if live is not None:
        have = set(keys(live))
        lost = [e for e in synced if (e["type"], e["imdb"]) not in have]
        suspect = cache.setdefault(MDB_SUSPECT, {})
        if lost and have <= set(keys(synced)) and all(mkey(e) in suspect for e in lost):
            # only a title or two never made it in: MDBList didn't know them when they were added. Leave them out
            # until the next day rather than rebuild the whole list (a list emptied or edited by hand is still rebuilt)
            for e in lost:
                if not by_tmdb(mkey(e)):         # known by TMDB id: just added again, that way
                    missing[mkey(e)] = today.isoformat()
            lost = [e for e in lost if mkey(e) in missing]
            if lost:
                print(f"MDBList doesn't know {len(lost)} title(s) yet ({', '.join(e['imdb'] for e in lost)}): "
                      f"left out until MDBList knows them (looked up every run).")
                REPORT["notes"].append(f"The {label} list: MDBList doesn't know {', '.join(e['imdb'] for e in lost)} "
                                       f"yet, so it's left out until MDBList knows it (looked up every run).")
            synced = [e for e in synced if mkey(e) not in missing and mkey(e) not in BY_TMDB or (e["type"], e["imdb"]) in have]
            cache[key] = synced
            desired = [e for e in desired if mkey(e) not in missing]
            save(cache)
    if live is not None and set(keys(live)) != set(keys(synced)):
        # cache.json was deleted/reset, or the list was edited/emptied on mdblist.com: the saved
        # order can't be trusted, so remove whatever is really there and rebuild it.
        print("The list holds", len(live), "items but the cache expected", len(synced),
              "- rebuilding it from scratch.")
        if synced or live:
            REPORT["notes"].append(f"The {label} list didn't match what was saved (edited on mdblist.com, "
                                   "or cache.json was reset), so it was rebuilt.")
        synced = live
        resume = False
    elif keys(desired) == keys(synced):
        print(f"{label} list checked against MDBList: it is correct.")
        checked[key] = today.isoformat()
        save(cache)
        return "same"
    else:
        want = set(keys(desired))
        if [k for k in keys(synced) if k in want] == keys(desired):
            # only titles to take off (the rest keep their order): remove just those, no rebuild
            gone = [e for e in synced if (e["type"], e["imdb"]) not in want]
            print("Removing", len(gone), "titles; the rest stay as they are.")
            for i in range(0, len(gone), ADD_BATCH):
                if not mdb_items_call(list_id, "remove", gone[i:i + ADD_BATCH]):
                    return "limit"
                done = {(e["type"], e["imdb"]) for e in gone[:i + ADD_BATCH]}
                cache[key] = [e for e in synced if (e["type"], e["imdb"]) not in done]
                save(cache)
                time.sleep(ADD_DELAY)
            checked[key] = today.isoformat()
            save(cache)
            return "changed"
        resume = bool(synced) and keys(desired)[:len(synced)] == keys(synced)
    if resume:
        print("Carrying on where the last run stopped:", len(synced), "already in the list.")
        desired_todo, added = desired[len(synced):], list(synced)
    else:
        desired_todo, added = desired, []
    if synced and not resume:
        print("Clearing", len(synced), "old items so the order can be rebuilt...")
        for i in range(0, len(synced), ADD_BATCH):
            if not mdb_items_call(list_id, "remove", synced[i:i + ADD_BATCH]):
                return "limit"
            time.sleep(ADD_DELAY)
        cache[key] = []
        save(cache)

    calls = len(list(batches(desired_todo, ADD_BATCH)))
    print("Adding", len(desired_todo), "items, newest first, in", calls, "MDBList calls...")
    for group in batches(desired_todo, ADD_BATCH):
        for e in group:
            print(" ", e["date"], e["title"])
        if not mdb_items_call(list_id, "add", group):
            cache[key] = added
            save(cache)
            return "limit"
        added += [{"type": e["type"], "imdb": e["imdb"]} for e in group]
        for e in group:
            if mkey(e) in NOT_FOUND:
                cache.setdefault(MDB_SUSPECT, {})[mkey(e)] = today.isoformat()
        cache[key] = added
        save(cache)
        time.sleep(ADD_DELAY)
    if any(mkey(e) in NOT_FOUND for e in desired_todo):
        checked.pop(key, None)        # MDBList didn't know one: the next run reads the list to see which (owner)
    else:
        checked[key] = today.isoformat()
    save(cache)
    return "changed"


def sync_archive(cache, today, name, fixed_id, wanted, latest=()):
    """The all-time list: never loses a title (except one now in the Latest 4K list). Each day it only ADDS what's new (at the bottom, about one MDBList
    call). Once a month it is rebuilt newest 4K release first (about 130 calls), keeping titles that no longer
    qualify in their place by date. Once a week it checks the real list and re-adds anything that went missing.
    It never holds a title the Latest 4K list holds right now (`latest`): the monthly rebuild drops any such title.
    With no memory of what was put in it (a new or reset cache.json), whatever is in it is replaced, newest first.
    Returns (status, added entries)."""
    fresh = SYNCED_ARCHIVE not in cache and ARCHIVE_EVER not in cache
    latest = set(latest)
    synced = cache.get(SYNCED_ARCHIVE, [])
    have = {e["imdb"] for e in synced}
    checked = cache.setdefault(VERIFIED, {})
    due = checked.get(SYNCED_ARCHIVE, "") < (today - dt.timedelta(days=LIST_CHECK_DAYS)).isoformat()
    month = today.strftime("%Y-%m")
    rebuilding = checked.get(SYNCED_ARCHIVE + "_rebuilding")
    reorder = bool(synced) and not rebuilding and checked.get(SYNCED_ARCHIVE + "_order", "") < month
    # the order the list should have: everything wanted plus everything already in it, newest 4K release first
    dates = {e["imdb"]: e.get("date", "") for e in synced}
    wanted_ids = {w["imdb"] for w in wanted}
    target = list(wanted) + [e for e in synced if e["imdb"] not in wanted_ids and e["imdb"] not in latest]
    for e in target:
        e.setdefault("date", dates.get(e["imdb"], ""))
    target.sort(key=lambda e: e.get("date") or "", reverse=True)          # stable: same-day order is kept
    todo = [e for e in target if e["imdb"] not in have]
    if not todo and not due and not reorder and not rebuilding:
        return "same", []
    missing = checked.get(SYNCED_ARCHIVE + "_missing", "")
    if missing and missing > (today - dt.timedelta(days=LIST_CHECK_DAYS)).isoformat() and not synced:
        return "missing", []                       # not created yet: look again once a week, not every day
    list_id = find_list_id(name, os.environ.get("MDBLIST_ARCHIVE_LIST_ID"), required=False)
    if not list_id:
        checked[SYNCED_ARCHIVE + "_missing"] = today.isoformat()
        save(cache)
        return "missing", []
    checked.pop(SYNCED_ARCHIVE + "_missing", None)
    if fresh:                                        # no memory of it: empty whatever is there, then fill it in order
        reorder = True
    if due and not reorder:
        live = mdb_list_items(list_id)
        if live is not None:
            live_ids = {e["imdb"] for e in live}
            synced = [e for e in synced if e["imdb"] in live_ids]                 # removed by hand: add again
            kept = {e["imdb"] for e in synced}
            synced += [e for e in live if e["imdb"] not in kept]
            have = {e["imdb"] for e in synced}
            todo = [e for e in target if e["imdb"] not in have]
    if not synced and not rebuilding:
        checked[SYNCED_ARCHIVE + "_order"] = month     # a first fill goes in newest first already
    if not fresh:                                    # (a fresh list stays "fresh" until it has been emptied)
        cache[ARCHIVE_EVER] = sorted(set(cache.get(ARCHIVE_EVER, [])) | {e["imdb"] for e in synced})
    if reorder:                                      # the monthly rebuild: empty it, then add everything in order
        live = mdb_list_items(list_id)
        gone = live if live is not None else synced
        if gone or not fresh:
            print(f"--- All-time 4K list: rebuild, newest first ({len(gone)} titles out, {len(target)} in)...")
        for i in range(0, len(gone), ADD_BATCH):     # out of calls part way: the next run empties the rest
            if not mdb_items_call(list_id, "remove", gone[i:i + ADD_BATCH]):
                return "limit", []
            time.sleep(ADD_DELAY)
        synced, have = [], set()
        cache[SYNCED_ARCHIVE] = synced
        checked[SYNCED_ARCHIVE + "_rebuilding"] = month   # emptied: later runs carry on adding, in order
        save(cache)
        todo = list(target)
    if todo:
        print(f"--- All-time 4K list: adding {len(todo)} titles in {len(list(batches(todo, ADD_BATCH)))} MDBList calls...")
    added = []
    ever = set(cache.get(ARCHIVE_EVER, [])) | {e["imdb"] for e in synced}   # every title it has ever held
    for group in batches(todo, ADD_BATCH):           # films and shows in separate calls, so the order holds
        if not mdb_items_call(list_id, "add", group):
            cache[SYNCED_ARCHIVE] = synced
            save(cache)
            return "limit", added
        synced += [{"type": e["type"], "imdb": e["imdb"], "date": e.get("date", "")} for e in group]
        added += [e for e in group if e["imdb"] not in ever]     # really new, not put back by the monthly rebuild
        ever |= {e["imdb"] for e in group}
        cache[ARCHIVE_EVER] = sorted(ever)
        cache[SYNCED_ARCHIVE] = synced
        save(cache)
        time.sleep(ADD_DELAY)
    if checked.pop(SYNCED_ARCHIVE + "_rebuilding", None) or reorder:
        checked[SYNCED_ARCHIVE + "_order"] = month
    checked[SYNCED_ARCHIVE] = today.isoformat()
    save(cache)
    return ("changed" if added or reorder else "same"), added


def votes_txt(e):
    return f"{e['votes']:,}" if isinstance(e.get("votes"), int) else "—"


def soon_lines(label, want, today, start, cutoff):
    """The summary's look at the next 7 days for one list: what's entering and what's leaving."""
    week = today + dt.timedelta(days=7)
    if label == "VOD":
        out = vod_upcoming_lines()
        vod_start = today - dt.timedelta(days=VOD_DAYS - 1)          # a film leaves once older than VOD_DAYS
        leaving = [(dt.date.fromisoformat(e["date"]) + dt.timedelta(days=VOD_DAYS), e) for e in want
                   if e.get("date") and e["date"] < (vod_start + dt.timedelta(days=7)).isoformat()]
    else:
        coming = [e for e in want if e.get("date") and e["date"] > today.isoformat()]
        out = [f"**Out in the next {LOOKAHEAD_DAYS} days — already in the list ({len(coming)}):**", ""]
        out += [f"- {e['date']} — {e['title']}" for e in sorted(coming, key=lambda e: e["date"])] or ["- none"]
        out.append("")
        nxt = start_date(week)                                       # the window drops a whole month on the 1st
        on = dt.date(week.year, week.month, 1)                       # the day it happens
        leaving = [(on, e) for e in want if e.get("date") and e["date"] < nxt.isoformat()] if nxt > start else []
        if BD_KEEP and label.startswith("Blu-ray"):
            leaving = []                                             # these stay past 12 months, until a 4K comes out
    out += [f"**Leaving in the next 7 days ({len(leaving)}):**", ""]
    out += [f"- leaves {d} — {e['date']} — {e['title']}" for d, e in sorted(leaving, key=lambda x: (x[0], x[1]["date"]))] or ["- none"]
    return out + [""]


def vod_upcoming_lines():
    """The summary's "coming in the next 7 days" for the VOD list."""
    up = REPORT.get("vod_upcoming") or []
    out = []
    for head, pick in (("Cinema → VOD", lambda k: k.startswith("Cinema")),
                       ("Streaming", lambda k: not k.startswith("Cinema"))):   # incl. straight-to-VOD rentals
        rows = [x for x in up if pick(x[2])]
        out += [f"**Coming in the next {VOD_UPCOMING_DAYS} days — {head} ({len(rows)}):**", ""]
        out += [f"- {d} — {t}" + ("" if k == head else f" — {k}") + f" — *{w}*" for d, t, k, w in rows] or ["- none known yet"]
        out.append("")
    return out


def write_summary(today, start, cutoff, results, skipped, archive=None, attention=True):
    """A short report for the run's page on GitHub (Actions -> the run -> Summary), also printed to the log."""
    out = [f"## MDBList update — {today}", "",
           f"Releases from **{start}** to **{cutoff}**.", ""]
    for label, name, status, want, before, gone in results:
        new = [e for e in want if e["imdb"] not in before]
        done = status in ("changed", "same")
        out += [f"### {label} list — {name}", "",
                f"**{len(want)}** titles · {len(new)} new · {len(gone)} removed · status: {status}", ""]
        if new:
            out += [f"**{'Added' if done else 'To add'} ({len(new)}):**", ""]
            out += [f"- {e['date']} — {e['title']}" + (f" — *{e['upgrade']}*" if e.get("upgrade") else "")
                    + (f" — {e['kind']}" if e.get("kind") else "") for e in new[:40]]
            if len(new) > 40:
                out.append(f"- …and {len(new) - 40} more (all in the full list below)")
            out.append("")
        if gone:
            out += [f"**{'Removed' if done else 'To remove'} ({len(gone)}):**", ""]
            out += [f"- {d or '?'} — {t} — *{r}*" for d, t, r in gone] + [""]
        if want:
            out += [f"<details><summary>Full {label} list — {len(want)} titles, newest first</summary>", "",
                    "| # | Date | Title | TMDB votes | IMDb |", "|---|---|---|---|---|"]
            out += [f"| {n} | {e['date']} | {e['title'].replace('|', '/')}"
                    + (f" — *{e['upgrade']}*" if e.get("upgrade") else "") + (f" — {e['kind']}" if e.get("kind") else "")
                    + f" | {votes_txt(e)} | {e['imdb']} |"
                    for n, e in enumerate(want, 1)]
            out += ["", "</details>", ""]
        out += soon_lines(label, want, today, start, cutoff)
    if archive:
        status, added, total = archive
        out += [f"### All-time 4K list — {ARCHIVE_LIST_NAME}", "",
                f"**{total}** titles · {len(added)} added · never removed · status: {status}", ""]
        if added:
            out += [f"**Added ({len(added)}):**", ""] + [f"- {e['date']} — {e['title']}" for e in added[:40]]
            if len(added) > 40:
                out.append(f"- …and {len(added) - 40} more")
            out.append("")
    for k in REPORT:
        REPORT[k] = list(dict.fromkeys(REPORT[k]))
    if REPORT["attention"]:
        out += ["### ⚠️ Needs attention", ""] + [f"- {x}" for x in REPORT["attention"]] + [""]
    if REPORT["notes"]:
        out += ["### Notes", ""] + [f"- {x}" for x in REPORT["notes"]] + [""]
    if skipped:
        out += ["### Titles not added", ""]
        out += [f"- {n} × {reason}" for reason, n in sorted(skipped.items(), key=lambda x: -x[1])] + [""]
    text = "\n".join(out)
    print("\n" + text)
    if attention:
        with open(os.environ.get("ATTENTION_FILE", "attention.md"), "w", encoding="utf-8") as f:
            f.write("".join(f"- {x}\n" for x in REPORT["attention"]))   # empty file = all fine
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")

if __name__ == "__main__":
    main()
