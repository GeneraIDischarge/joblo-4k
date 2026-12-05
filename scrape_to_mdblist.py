"""JoBlo 4K Blu-ray pages (2026 -> upcoming) -> TMDB match -> MDBList static list."""
import os, re, json, sys, time, datetime as dt
import requests
from bs4 import BeautifulSoup

TMDB_KEY = os.environ["TMDB_API_KEY"]
MDB_KEY = os.environ["MDBLIST_API_KEY"]
LIST_NAME = os.environ.get("MDBLIST_LIST_NAME", "JoBlo 4K Blu-ray")
START = os.environ.get("START_MONTH", "2026-01")
MONTHS_AHEAD = int(os.environ.get("MONTHS_AHEAD", "3"))   # 3 = includes upcoming months

CACHE_FILE, OVERRIDE_FILE = "cache.json", "overrides.json"
UA = {"User-Agent": "Mozilla/5.0 (personal list updater)"}
MDB = "https://api.mdblist.com"


def load(path, default):
    return json.load(open(path)) if os.path.exists(path) else default


def save(cache):
    json.dump(cache, open(CACHE_FILE, "w"), indent=2, ensure_ascii=False)


# ---------- scraping (oldest month first, so newest items are added last) ----------
def month_urls():
    y, m = map(int, START.split("-"))
    t = dt.date.today()
    ey, em = t.year, t.month + MONTHS_AHEAD
    while em > 12:
        em -= 12; ey += 1
    while (y, m) <= (ey, em):
        yield f"https://www.joblo.com/new-movies/{y}/{m:02d}/4k-blu-ray/date/"
        m += 1
        if m > 12:
            m, y = 1, y + 1


def scrape_month(url):
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def scrape_month(url):
    r = requests.get(url, headers=BROWSER, timeout=30)
    if r.status_code == 200:
        soup = BeautifulSoup(r.text, "html.parser")
        out = []
        for h in soup.find_all("h2"):
            a = h.find("a", href=True)
            if a and "amazon.com" in a["href"]:
                t = h.get_text(" ", strip=True)
                if t not in out:
                    out.append(t)
        return out
    print("direct fetch blocked:", r.status_code, "- trying reader proxy")
    for attempt in range(3):
        time.sleep(4)
        p = requests.get("https://r.jina.ai/" + url, timeout=90)
        if p.status_code == 200:
            found = re.findall(r"^## \[(.+?)\]\(https://www\.amazon\.com/exec/obidos", p.text, re.M)
            out = []
            for t in found:
                if t not in out:
                    out.append(t)
            return out
        print("proxy status:", p.status_code)
        time.sleep(10)
    return []


# ---------- title cleaning ----------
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


# ---------- TMDB ----------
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


# ---------- MDBList ----------
def find_list_id():
    r = requests.get(f"{MDB}/lists/user", params={"apikey": MDB_KEY}, timeout=30)
    r.raise_for_status()
    lists = r.json()
    for l in lists:
        if l.get("name") == LIST_NAME:
            return l["id"]
    names = [l.get("name") for l in lists]
    sys.exit(f"List {LIST_NAME!r} not found. Create a STATIC list with that exact name on mdblist.com. Your lists: {names}")


def post_items(list_id, items):
    """items: list of cache entries. Posts in chunks; marks them posted on success."""
    for i in range(0, len(items), 200):
        chunk = items[i:i + 200]
        body = {"movies": [{"imdb": v["imdb"]} for v in chunk if v["type"] == "movie"],
                "shows": [{"imdb": v["imdb"]} for v in chunk if v["type"] == "show"]}
        r = requests.post(f"{MDB}/lists/{list_id}/items/add", params={"apikey": MDB_KEY},
                          json=body, timeout=60)
        print("MDBList:", r.status_code, r.text[:300])
        if r.status_code not in (200, 201):
            return False
        for v in chunk:
            v["posted"] = True
        time.sleep(1)
    return True


def main():
    cache = load(CACHE_FILE, {})
    overrides = load(OVERRIDE_FILE, {})
    order = list(cache.keys())          # keeps chronological order of discovery
    n = 0
    total = 0
    for url in month_urls():
        titles = scrape_month(url)
        total += len(titles)
        print(url, "->", len(titles), "| running total:", total)
        for raw in titles:
            if raw in cache:
                continue
            if raw in overrides:
                cache[raw] = {**overrides[raw], "matched": "(override)", "posted": False}
            else:
                m = match(raw)
                if not m:
                    print(f"UNMATCHED: {raw!r}  (add to overrides.json)")
                    continue
                cache[raw] = m
                print(f"matched: {raw!r} -> {m['matched']} {m['imdb']}")
            order.append(raw)
            n += 1
            if n % 50 == 0:
                save(cache)
        time.sleep(1)                   # be polite to JoBlo
    save(cache)
    print(f"TOTAL releases found on JoBlo: {total} | matched: {len(cache)}")

    todo = [cache[k] for k in order if not cache[k].get("posted")]
    print(len(todo), "items to add")
    if todo:
        post_items(find_list_id(), todo)
    save(cache)


if __name__ == "__main__":
    main()
