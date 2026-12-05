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

CACHE_FILE, OVERRIDE_FILE = "cache.json", "overrides.json"
SYNCED = "__synced__"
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
        ("reader-html", "https://r.jina.ai/" + url,
         {"X-Return-Format": "html", "X-No-Cache": "true"}, "html"),
        ("reader-text", "https://r.jina.ai/" + url, {"X-No-Cache": "true"}, "md"),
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
    is_tv = bool(re.search(r"complete (series|\w+ season)|season", t, re.I))
    t = re.sub(r"[:\-–]?\s*(The )?Complete (Series|\w+ Season).*$", "", t, flags=re.I)
    if " - " in t:
        t = t.split(" - ")[0]
    t = re.sub(r"\b\d+(st|nd|rd|th)\s+Anniversary\b.*$", "", t, flags=re.I)
    t = re.sub(r"\b(Collector.?s Edition|Limited Edition|Special Edition|Ultimate Edition|"
               r"Unrated|Repackage|Steelbook|UHD|4K)\b", " ", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" :-–,")
    return t, year, is_tv


def tmdb(path, **params):
    r = requests.get(f"https://api.themoviedb.org/3/{path}",
                     params={"api_key": TMDB_KEY, **params}, timeout=30)
    r.raise_for_status()
    return r.json()


def search_kinds(q, year, is_tv):
    for kind in (["tv", "movie"] if is_tv else ["movie", "tv"]):
        params = {"query": q}
        if year:
            params["year" if kind == "movie" else "first_air_date_year"] = year
        res = tmdb(f"search/{kind}", **params).get("results", [])
        if not res and year:
            params.pop("year", None)
            params.pop("first_air_date_year", None)
            res = tmdb(f"search/{kind}", **params).get("results", [])
        if res:
            hit = res[0]
            imdb = tmdb(f"{kind}/{hit['id']}/external_ids").get("imdb_id")
            if imdb:
                return {"type": "movie" if kind == "movie" else "show", "imdb": imdb,
                        "matched": hit.get("title") or hit.get("name")}
    return None


def match(raw):
    q, year, is_tv = clean(raw)
    if not q:
        return None
    found = search_kinds(q, year, is_tv)
    if not found and ":" in q:
        found = search_kinds(q.split(":")[0].strip(), year, is_tv)
    return found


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
    overrides = load(OVERRIDE_FILE, {})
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

    found = [(d, t) for d, t in found if d <= cutoff]
    found.sort(key=lambda x: -x[0].toordinal())          # NEWEST FIRST (stable within a day)
    print(len(found), "releases dated up to", cutoff)

    desired, seen = [], set()
    for d, raw in found:
        entry = cache.get(raw)
        if entry is None:
            if raw in overrides:
                entry = {**overrides[raw], "matched": "(override)"}
            else:
                try:
                    entry = match(raw)
                except Exception as e:
                    print("  TMDB error for", repr(raw), e)
                    continue
                if not entry:
                    print("  UNMATCHED:", repr(raw), "(add to overrides.json)")
                    continue
                print("  matched:", repr(raw), "->", entry["matched"], entry["imdb"])
        entry["date"] = d.isoformat()
        cache[raw] = entry
        if entry["imdb"] not in seen:
            seen.add(entry["imdb"])
            desired.append({"type": entry["type"], "imdb": entry["imdb"], "title": raw, "date": entry["date"]})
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
