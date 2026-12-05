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


def parse_html(html, year):
    soup = BeautifulSoup(html, "html.parser")
    cur, out = None, []
    for h in soup.find_all("h2"):
        a = h.find("a", href=True)
        text = h.get_text(" ", strip=True)
        if a and "amazon.com" in a["href"]:
            if cur:
                out.append((cur, text))
        else:
            d = to_date(year, text)
            if d:
                cur = d
    return dedupe(out)


def parse_markdown(md, year):
    cur, out = None, []
    for line in md.splitlines():
        s = line.strip()
        t = re.match(r"^#+\s*\[([^\]]+)\]\(https?://www\.amazon\.com/exec/obidos[^)]*\)", s)
        if t:
            if cur:
                out.append((cur, t.group(1).strip()))
            continue
        h = re.match(r"^#+\s*(.+)$", s)
        if h:
            d = to_date(year, h.group(1))
            if d:
                cur = d
    return dedupe(out)


def scrape_month(year, url):
    try:
        r = requests.get(url, headers=BROWSER, timeout=30)
        if r.status_code == 200:
            return parse_html(r.text, year)
        print("  direct fetch status:", r.status_code, "- trying reader proxy")
    except Exception as e:
        print("  direct error:", e, "- trying reader proxy")
    for attempt in range(3):
        time.sleep(4)
        try:
            p = requests.get("https://r.jina.ai/" + url, timeout=90)
        except Exception as e:
            print("  proxy error:", e)
            continue
        if p.status_code == 200:
            return parse_markdown(p.text, year)
        print("  proxy status:", p.status_code)
        time.sleep(10)
    return []


def clean(raw):
    year = None
    m = re.search(r"\((\d{4})\)", raw)
    if m:
        year = int(m.group(1))
    t = re.sub(r"\([^)]*\)", "", raw)
    is_tv = bool(re.search(r"complete (series|\w+ season)|season", t, re.I))
    t = re.sub(r"[:\-–]?\s*The Complete (Series|\w+ Season).*$", "", t, flags=re.I)
    if " - " in t:
        t = t.split(" - ")[0]
    t = re.sub(r"\b(4K|UHD|Steelbook)\b", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" :-"), year, is_tv


def tmdb(path, **params):
    r = requests.get(f"https://api.themoviedb.org/3/{path}",
                     params={"api_key": TMDB_KEY, **params}, timeout=30)
    r.raise_for_status()
    return r.json()


def match(raw):
    q, year, is_tv = clean(raw)
    if not q:
        return None
    for kind in (["tv", "movie"] if is_tv else ["movie", "tv"]):
        params = {"query": q}
        if year:
            params["year" if kind == "movie" else "first_air_date_year"] = year
        res = tmdb(f"search/{kind}", **params).get("results", [])
        if res:
            hit = res[0]
            imdb = tmdb(f"{kind}/{hit['id']}/external_ids").get("imdb_id")
            if imdb:
                return {"type": "movie" if kind == "movie" else "show", "imdb": imdb,
                        "matched": hit.get("title") or hit.get("name")}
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
    overrides = load(OVERRIDE_FILE, {})
    found, total = [], 0
    for year, month, url in month_urls(cutoff):
        print(url)
        items = scrape_month(year, url)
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
