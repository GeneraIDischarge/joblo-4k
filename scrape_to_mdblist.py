"""JoBlo 4K Blu-ray pages (2026 -> upcoming) -> TMDB match -> MDBList static list."""
import os, re, json, sys, time, datetime as dt
import requests
from bs4 import BeautifulSoup

TMDB_KEY = os.environ["TMDB_API_KEY"]
MDB_KEY = os.environ["MDBLIST_API_KEY"]
LIST_NAME = os.environ.get("MDBLIST_LIST_NAME", "JoBlo 4K Blu-ray")
START = os.environ.get("START_MONTH", "2026-01")
MONTHS_AHEAD = int(os.environ.get("MONTHS_AHEAD", "3"))

CACHE_FILE, OVERRIDE_FILE = "cache.json", "overrides.json"
MDB = "https://api.mdblist.com"
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def load(path, default):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def save(cache):
    with open(CACHE_FILE, "w") as f:
        json.dump(cache, f, indent=2, ensure_ascii=False)


def month_urls():
    y, m = map(int, START.split("-"))
    t = dt.date.today()
    ey, em = t.year, t.month + MONTHS_AHEAD
    while em > 12:
        em -= 12
        ey += 1
    while (y, m) <= (ey, em):
        yield f"https://www.joblo.com/new-movies/{y}/{m:02d}/4k-blu-ray/date/"
        m += 1
        if m > 12:
            m, y = 1, y + 1


def dedupe(items):
    out = []
    for t in items:
        if t and t not in out:
            out.append(t)
    return out


def scrape_direct(url):
    r = requests.get(url, headers=BROWSER, timeout=30)
    if r.status_code != 200:
        print("  direct fetch status:", r.status_code)
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    found = []
    for h in soup.find_all("h2"):
        a = h.find("a", href=True)
        if a and "amazon.com" in a["href"]:
            found.append(h.get_text(" ", strip=True))
    return dedupe(found)


def scrape_proxy(url):
    for attempt in range(3):
        time.sleep(4)
        try:
            p = requests.get("https://r.jina.ai/" + url, timeout=90)
        except Exception as e:
            print("  proxy error:", e)
            continue
        if p.status_code == 200:
            found = re.findall(r"^#+\s*\[([^\]]+)\]\(https?://www\.amazon\.com/exec/obidos[^)]*\)", p.text, re.M)
            return dedupe([f.strip() for f in found])
        print("  proxy status:", p.status_code)
        time.sleep(10)
    return []


def scrape_month(url):
    got = None
    try:
        got = scrape_direct(url)
    except Exception as e:
        print("  direct error:", e)
    if got is None:
        print("  trying reader proxy")
        got = scrape_proxy(url)
    return got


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
                        "matched": hit.get("title") or hit.get("name"), "posted": False}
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


def post_items(list_id, items):
    for i in range(0, len(items), 200):
        chunk = items[i:i + 200]
        body = {"movies": [{"imdb": v["imdb"]} for v in chunk if v["type"] == "movie"],
                "shows": [{"imdb": v["imdb"]} for v in chunk if v["type"] == "show"]}
        r = requests.post(f"{MDB}/lists/{list_id}/items/add", params={"apikey": MDB_KEY},
                          json=body, timeout=60)
        print("MDBList add:", r.status_code, r.text[:300])
        if r.status_code not in (200, 201):
            return False
        for v in chunk:
            v["posted"] = True
        time.sleep(1)
    return True


def main():
    cache = load(CACHE_FILE, {})
    overrides = load(OVERRIDE_FILE, {})
    order = list(cache.keys())
    total = 0
    count = 0
    for url in month_urls():
        print(url)
        titles = scrape_month(url)
        total += len(titles)
        print("  ->", len(titles), "titles | running total:", total)
        for raw in titles:
            if raw in cache:
                continue
            if raw in overrides:
                cache[raw] = {**overrides[raw], "matched": "(override)", "posted": False}
            else:
                try:
                    m = match(raw)
                except Exception as e:
                    print("  TMDB error for", repr(raw), e)
                    continue
                if not m:
                    print("  UNMATCHED:", repr(raw), "(add to overrides.json)")
                    continue
                cache[raw] = m
                print("  matched:", repr(raw), "->", m["matched"], m["imdb"])
            order.append(raw)
            count += 1
            if count % 50 == 0:
                save(cache)
        time.sleep(1)
    save(cache)
    print("TOTAL releases found on JoBlo:", total, "| matched:", len(cache))
    if total == 0:
        sys.exit("Found 0 releases - JoBlo and the proxy both failed. Send this log to Claude.")

    todo = [cache[k] for k in order if not cache[k].get("posted")]
    print(len(todo), "items to add")
    if todo:
        ok = post_items(find_list_id(), todo)
        if not ok:
            save(cache)
            sys.exit("MDBList add failed - see MDBList add line above.")
    save(cache)
    print("DONE")


if __name__ == "__main__":
    main()
