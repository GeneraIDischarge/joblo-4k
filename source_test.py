"""Source test: visits each candidate site FROM GITHUB and reports what it really gets.
Changes nothing: no MDBList, no TMDB, no cache. Safe to run any time."""
import html
import re, time
import requests

# Add any site you want tested to this list: ("name", "address")
CANDIDATES = [
    ("JoBlo - 4K Blu-ray Dec 2026 (main source)", "https://www.joblo.com/new-movies/2026/12/4k-blu-ray/date/"),
    ("blu-ray.com mobile - coming soon 4K", "https://m.blu-ray.com/movies/movies.php?show=comingsoon&ultrahd=1"),
    ("blu-ray.com mobile - new 4K releases", "https://m.blu-ray.com/movies/movies.php?show=newreleases&ultrahd=1"),
    ("blu-ray.com mobile - news", "https://m.blu-ray.com/news/index.php"),
    ("blu-ray.com - release dates Dec 2026", "https://www.blu-ray.com/movies/releasedates.php?year=2026&month=12"),
    ("blu-ray.com - 4K search, newest", "https://www.blu-ray.com/movies/search.php?action=search&ultrahd=1&sortby=releasetimestamp"),
    ("HD Report - 4K releases Jan 2026", "https://hd-report.com/2026/01/01/4k-blu-ray-releases-january-2026"),
    ("HD Report - 4K release dates", "https://hd-report.com/?p=89423"),
    ("High-Def Digest - 4K release dates", "https://ultrahd.highdefdigest.com/releasedates.html"),
    ("HD Movie Source - all 4K", "https://www.hdmoviesource.com/All-4K-Ultra-HD-Blu-ray-s/1138.htm"),
    ("HD Movie Source - 4K TV", "https://www.hdmoviesource.com/4K-Ultra-HD-Blu-ray-TV-Shows-s/631.htm"),
    ("releases.com - 4K coming in 6 weeks", "https://www.releases.com/hot/tv-series_movies_4k-blu-ray/in-6-weeks/dy"),
    ("releases.com - 4K calendar", "https://www.releases.com/calendar/tv-series_movies_4k-blu-ray"),
    ("HighDefDiscNews - new 4K releases", "https://highdefdiscnews.com/"),
    ("The Digital Bits - 4K release list", "https://thedigitalbits.com/tag/the-4k-ultra-hd-release-list"),
    ("Home Theater Forum - pre-orders", "https://www.hometheaterforum.com/articles/amazon-pre-orders/"),
    ("HD Report - 4K release dates (old address)", "https://hd-report.com/4k-ultra-hd-blu-ray-release-dates"),
    ("HighDefDiscNews - upcoming 4K list (by date)", "https://highdefdiscnews.com/upcoming-4k-uhd-blu-ray-releases"),
    ("blu-ray.com - This Week on Blu-ray (news)", "https://m.blu-ray.com/news/newsitem.php?id=37443"),
    ("High-Def Digest - news (weekly 4K shopping guides)", "https://www.highdefdigest.com/news/"),
    ("HD Movie Source - 4K (movies + TV)", "https://www.hdmoviesource.com/4K-Ultra-HD-Blu-ray-s/637.htm"),
    ("Arrow Films - new 4K", "https://www.arrowfilms.com/c/new-in/4k-ultra-hd/"),
    ("Physical Media News - upcoming", "https://physicalmedia.news/upcoming/"),
    ("HMV - 4K pre-orders", "https://hmv.com/store/film-tv/blu-ray-4k-ultra-hd-pre-orders?sort=ReleasedDateOrder%20asc"),
]
# A title we know is out on Dec 8, 2026 - a good source should mention it.
CHECK_TITLE = "Jerry Maguire"

BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
}
WAYS = [
    ("direct", lambda u: (u, BROWSER)),
    ("reader-text", lambda u: ("https://r.jina.ai/" + u, {"X-No-Cache": "true"})),
    ("reader-html", lambda u: ("https://r.jina.ai/" + u, {"X-No-Cache": "true", "X-Return-Format": "html"})),
]
BLOCK_WORDS = ("just a moment", "captcha", "verify you are human", "access denied", "attention required",
               "enable javascript and cookies", "are you a robot", "request blocked")
DATE_RE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}(st|nd|rd|th)?,? 20\d\d\b"
                     r"|\b\d{1,2}/\d{1,2}/(20)?\d\d\b|\b20\d\d-\d\d-\d\d\b", re.I)


def show(text):
    """Print the part of the page that looks like a release list."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    hits = [i for i, l in enumerate(lines) if DATE_RE.search(l) or "4k" in l.lower()]
    start = max(0, hits[len(hits) // 4] - 3) if hits else 0      # skip menus at the top
    for l in lines[start:start + 25]:
        print("      |", l[:150])


def real_sources():
    """Run the main script's own readers, exactly as the daily update does, and count what they find."""
    import os, datetime as dt
    os.environ.setdefault("TMDB_API_KEY", "not-needed")
    os.environ.setdefault("MDBLIST_API_KEY", "not-needed")
    import scrape_to_mdblist as s
    today = dt.date.today()
    first = today.replace(day=1)
    cutoff = today + dt.timedelta(days=s.LOOKAHEAD_DAYS - 1)
    out = []
    print("=" * 70)
    print("THE SOURCES THE DAILY UPDATE USES (its own readers)")
    for y, m, url in s.month_urls(first, cutoff):
        items = s.scrape_month(y, url)
        print(f"  JoBlo {y}-{m:02d}: {len(items)} titles", [t for _, t in items[:8]])
        out.append((f"JoBlo {y}-{m:02d}", len(items)))
    pmn = s.physicalmedia(first, cutoff)
    print("  physicalmedia.news sample:", [t for _, t in pmn[:8]])
    out.append(("physicalmedia.news", len(pmn)))
    cal = s.bluray_calendar(first, cutoff)
    print("  blu-ray.com sample:", [t for _, t in cal[:8]])
    out.append(("blu-ray.com calendar", len(cal)))
    code, page = s.fetch(f"https://www.releases.com/calendar/tv-series_movies_4k-blu-ray/{today.year}-"
                         f"{s.MONTH_ABBR[today.month - 1]}", s.BROWSER)
    import re as _re
    print("  releases.com page:", code, len(page or ""), "chars,", (_re.findall(r"<title>([^<]*)", page or "") or ["no title"])[0][:100])
    print("  releases.com start:", (page or "")[:300].replace("\n", " "))
    rel = s.releases_calendar(first, cutoff)
    print("  releases.com sample:", [t for _, t in rel[:10]])
    out.append(("releases.com", len(rel)))
    hd = s.hdreport(first, cutoff)
    print("  hd-report sample:", [t for _, t in hd[:8]])
    out.append(("HD Report", len(hd)))
    return out


# Pages to print in full (first 400 lines), to write or fix a reader for them.
DUMP = [   # (name, url[, word: also print the raw HTML around each mention of it])
    ("blu-ray.com - Eureka (2023) Blu-ray page", "https://www.blu-ray.com/movies/Eureka-Blu-ray/391714/", "elease"),
    ("blu-ray.com search - Eureka, simple layout",
     "https://www.blu-ray.com/search/?quicksearch=1&quicksearch_country=all&quicksearch_keyword=Eureka&section=bluraymovies&sortby=relevance", "391714"),
]


def dump_pages():
    """Print the structure of each page: headings, list entries and links that look like archives."""
    for name, url, *word in DUMP:
        print("=" * 70)
        print("PAGE DUMP:", name)
        try:
            r = requests.get(url, headers=BROWSER, timeout=60)
            text = r.text
            print(f"  status {r.status_code}, {len(text)} bytes")
            if url.endswith(".txt"):
                for l in text.splitlines()[:60]:
                    print("  >", l[:200])
                continue
            parts = re.findall(r"<h[1-6][^>]*>.*?</h[1-6]>|<li[^>]*>.*?</li>", text, re.S | re.I)
            for w in word:
                for m in list(re.finditer(re.escape(w), text))[:25]:
                    print("  RAW>", re.sub(r"\s+", " ", text[max(0, m.start() - 250):m.end() + 250]))
            print(f"  {len(parts)} headings/list entries")
            heads = [p for p in parts if p.lower().startswith("<h")]
            print("  headings:", len(heads))
            for p in heads[:80]:
                print("  H>", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", p)).strip()[:150])
            print("  first 60 entries:")
            for p in parts[:60]:
                print("  >", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", p)).strip()[:180])
            for kw in ("archive", "released", "past", "previous", "older", "page/2", "calendar", "region", "(US)", "(UK)"):
                hits = sorted(set(re.findall(r'href="([^"]*' + re.escape(kw.lower()) + r'[^"]*)"', text.lower())))[:8]
                cnt = text.count(kw)
                if hits or cnt:
                    print(f"  '{kw}': {cnt} mentions, links {hits}")
        except Exception as e:
            print("  error", e)
        time.sleep(3)


def dv_probe():
    """Can a re-release's Dolby Vision be seen? Reads one blu-ray.com calendar page, prints what a 4K entry holds,
    then opens a few 4K disc pages and a few physicalmedia.news articles and shows any HDR / Dolby Vision wording."""
    code = requests.get("https://www.blu-ray.com/movies/releasedates.php?year=2026&month=12", headers=BROWSER, timeout=60)
    print("blu-ray.com calendar:", code.status_code, len(code.text), "bytes")
    lines = [l.strip() for l in code.text.splitlines() if l.strip().startswith("movies[") and " 4K" in l]
    for l in lines[:3]:
        print("  ENTRY>", l[:600])
    urls = []
    for l in lines[:6]:
        m_id, m_kw = re.search(r"\bid: (\d+)", l), re.search(r"title_keywords: '([^']*)'", l)
        if m_id and m_kw:
            urls.append(f"https://www.blu-ray.com/movies/{m_kw.group(1)}-Blu-ray/{m_id.group(1)}/")
    print("  disc page links found:", len(urls), urls[:3])
    for u in urls[:6]:
        time.sleep(3)
        r = requests.get(u, headers=BROWSER, timeout=60)
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))
        hits = sorted(set(m.group(0) for m in re.finditer(r".{0,60}(Dolby Vision|HDR10\+?|HDR).{0,60}", text)))
        print(f"  DISC {u} -> {r.status_code}; HDR mentions: {hits[:4]}")
    time.sleep(3)
    r = requests.get("https://physicalmedia.news/upcoming/", headers=BROWSER, timeout=60)
    links = list(dict.fromkeys(re.findall(r'href="(https://physicalmedia\.news/news/[^"]+)"', r.text)))
    print("physicalmedia.news upcoming:", r.status_code, "article links:", len(links))
    dv = 0
    for u in links[:6]:
        time.sleep(3)
        a = requests.get(u, headers=BROWSER, timeout=60)
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", a.text))
        hits = sorted(set(m.group(0) for m in re.finditer(r".{0,60}(Dolby Vision|HDR10\+?|new 4K|restoration|remaster).{0,60}", text, re.I)))
        dv += bool(hits)
        print(f"  ARTICLE {u} -> {a.status_code}; {hits[:3]}")
    print("articles mentioning HDR / restoration:", dv)
    for q in ("The Host 4K", "Enemy at the Gates 4K", "Jaws 4K", "La La Land 4K"):    # its search, one film at a time
        time.sleep(3)
        r = requests.get("https://physicalmedia.news/wp-json/wp/v2/posts", headers=BROWSER, timeout=60,
                         params={"search": q, "per_page": 5, "_fields": "link,title,date,content"})
        print(f"SEARCH {q!r} -> {r.status_code} {r.headers.get('content-type')}")
        try:
            posts = r.json()
        except ValueError:
            print("   not JSON:", r.text[:200])
            continue
        for p in posts[:5]:
            text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", p.get("content", {}).get("rendered", ""))))
            hits = [m.group(0) for m in re.finditer(r".{0,80}(restor|remaster|4K master|new 4K|scan).{0,80}", text, re.I)]
            print(f"   {p.get('date', '')[:10]} {html.unescape(p.get('title', {}).get('rendered', ''))[:80]} | {len(text)} chars")
            for h in hits[:4]:
                print("      >", h)


# Candidate backup sources for the VOD list (films first out to buy / rent digitally). Add any site here.
VOD_CANDIDATES = [
    ("releases.com - VOD calendar", "https://www.releases.com/calendar/movies_vod"),
    ("releases.com - VOD calendar Dec 2026", "https://www.releases.com/calendar/movies_vod/2026-dec"),
    ("releases.com - VOD coming in 6 weeks", "https://www.releases.com/hot/movies_vod/in-6-weeks/dy"),
    ("blu-ray.com - digital release dates Dec 2026", "https://www.blu-ray.com/digital/releasedates.php?year=2026&month=12"),
    ("What's on Netflix - coming soon", "https://www.whats-on-netflix.com/coming-soon/"),
    ("Netflix Tudum - new on Netflix", "https://www.netflix.com/tudum/articles/new-on-netflix"),
    ("When To Stream - VOD/Digital", "https://whentostream.com/category/streaming-film/vod-digital/"),
    ("When To Stream - streaming films", "https://whentostream.com/category/streaming-film/"),
    ("JustWatch US - upcoming", "https://www.justwatch.com/us/upcoming"),
    ("Rotten Tomatoes - at home, newest", "https://www.rottentomatoes.com/browse/movies_at_home/sort:newest"),
    ("Rotten Tomatoes - coming soon", "https://www.rottentomatoes.com/browse/movies_coming_soon/"),
    ("Movie Insider - streaming", "https://www.movieinsider.com/movies/streaming"),
    ("DVDsReleaseDates - digital releases", "https://www.dvdsreleasedates.com/digital-releases/"),
    ("Decider - new on streaming this week", "https://decider.com/category/new-on-streaming/"),
]
VOD_CHECK_TITLES = ("Wildwood",)    # out on VOD Tue 8 Dec 2026: a good source should name it


def vod_probe():
    """What each VOD candidate site gives from GitHub, and what TMDB's US digital dates give right now."""
    import os, datetime as dt
    rows = []
    for name, url in VOD_CANDIDATES:
        print("=" * 70)
        print(name, "\n  ", url)
        best = "FAILED"
        for way, make in WAYS:
            u, h = make(url)
            try:
                r = requests.get(u, headers=h, timeout=60)
                text = r.text
            except Exception as e:
                print(f"  {way}: error {e}")
                continue
            blocked = any(b in text.lower()[:3000] for b in BLOCK_WORDS)
            dates = len(DATE_RE.findall(text))
            found = [t for t in VOD_CHECK_TITLES if t.lower() in text.lower()]
            print(f"  {way}: status {r.status_code}, {len(text)} bytes, {dates} dates, blocked={blocked}, names {found or 'none'}")
            if r.status_code == 200 and not blocked and (found or dates > 5):
                show(text)
                best = f"OK via {way} ({dates} dates, {'names ' + ', '.join(found) if found else 'check title missing'})"
                break
            time.sleep(2)
        rows.append((name, best))
        time.sleep(3)
    if os.environ.get("TMDB_API_KEY") and os.environ["TMDB_API_KEY"] != "not-needed":
        print("=" * 70)
        print("TMDB - US digital releases, last 30 days (what the VOD list is built from)")
        os.environ.setdefault("MDBLIST_API_KEY", "not-needed")
        import scrape_to_mdblist as s
        try:
            want, out, start = s.vod_wanted(dt.date.today())
            for e in want:
                print(f"  {e['date']}  {e['title']}  ({e['votes']} votes)")
            print("  left out:", out)
            rows.append(("TMDB US digital dates", f"{len(want)} films qualify"))
        except Exception as e:
            rows.append(("TMDB US digital dates", f"error: {e}"))
    print("=" * 70)
    print("VOD SOURCES SUMMARY")
    for name, best in rows:
        print(f"  {name}: {best}")


def disc_probe(q):
    """Every blu-ray.com disc for this title (any country): its page, country flag and release date."""
    import re, time, html
    from urllib.parse import quote
    import os
    os.environ.setdefault("TMDB_API_KEY", "not-needed")
    os.environ.setdefault("MDBLIST_API_KEY", "not-needed")
    import scrape_to_mdblist as s
    if q.startswith("cal"):                          # does the calendar take a country? (earliest date anywhere)
        for c in ("", "US", "UK", "CA", "AU", "DE", "FR", "JP", "ES", "IT", "all"):
            for key in ("country", "c"):
                if not c and key == "c":
                    continue
                url = f"https://www.blu-ray.com/movies/releasedates.php?year=2026&month=12" + (f"&{key}={c}" if c else "")
                code, pg = s.fetch(url, s.BROWSER)
                rows = s.bluray_month(pg or "", discs=False)
                spidey = [f"{d} {t}" for d, t, _ in rows if "Brand New Day" in t]
                print(f"  {url[-22:]:>24} {code} {len(rows)} rows; Spider-Man: {spidey[:3]}; first: {[t for _, t, _ in rows[:3]]}")
                time.sleep(2)
        return
    code, page = s.fetch("https://www.blu-ray.com/search/?quicksearch=1&quicksearch_country=all"
                         f"&quicksearch_keyword={quote(q)}&section=bluraymovies", s.BROWSER)
    print("blu-ray.com search:", code, len(page or ""))
    seen = []
    for url, name in re.findall(r'href="(https://www\.blu-ray\.com/movies/[^"]+/\d+/)" title="([^"]+)"', page or ""):
        if url not in seen:
            seen.append(url)
    for url in seen[:30]:
        time.sleep(2)
        code, pg = s.fetch(url, s.BROWSER)
        day = re.search(r"Release Date (\w+ \d{1,2}, \d{4})", pg or "")
        flags = list(dict.fromkeys(re.findall(r"flags/([A-Za-z]{2})\.png", (pg or "")[:60000])))[:3]
        title = (re.findall(r"<title>([^<]*)", pg or "") or ["?"])[0]
        print(f"  {day.group(1) if day else 'no date':>20} | flags {flags} | {html.unescape(title)[:90]} | {url}")


def list_probe():
    """Reads (never changes) your MDBList lists: each list's id, item count and first titles."""
    import os
    key = os.environ.get("MDBLIST_API_KEY", "")
    r = requests.get("https://api.mdblist.com/lists/user", params={"apikey": key}, timeout=30)
    print("lists/user:", r.status_code)
    data = r.json()
    if isinstance(data, dict):
        data = data.get("lists") or data.get("data") or []
    for l in data:
        print(f"\n== {l.get('name')!r} id {l.get('id')} | items {l.get('items')} | "
              f"user {l.get('user_name') or l.get('username')} | dynamic {l.get('dynamic')} | slug {l.get('slug')}")
        r = requests.get(f"https://api.mdblist.com/lists/{l.get('id')}/items",
                         params={"apikey": key, "limit": 5000}, timeout=60)
        d = r.json() if r.status_code == 200 else {}
        rows = (d.get("movies") or []) + (d.get("shows") or []) if isinstance(d, dict) else (d or [])
        print(f"   really in it: {len(rows)} (status {r.status_code})")
        for pub in (f"https://mdblist.com/lists/{l.get('user_name') or l.get('username')}/{l.get('slug')}/json",):
            try:                                     # the public feed add-ons read (MDBList may cache it)
                pr = requests.get(pub, timeout=60)
                pj = pr.json() if pr.status_code == 200 else []
                print(f"   public feed: {len(pj) if isinstance(pj, list) else '?'} items (status {pr.status_code})")
            except Exception as e:
                print("   public feed failed:", e)
        for it in sorted(rows, key=lambda x: x.get("rank") or 0)[:6 if len(rows) > 150 else None]:
            print("   ", it.get("rank"), it.get("title"), it.get("release_year"), it.get("imdb_id"), it.get("mediatype"))


def person_probe(name):
    """Read-only: a person's TMDB film/TV credits with 1000+ votes (what makes a "known actor")."""
    import os
    key = os.environ.get("TMDB_API_KEY", "")
    r = requests.get("https://api.themoviedb.org/3/search/person", params={"api_key": key, "query": name}, timeout=30).json()
    for p in (r.get("results") or [])[:1]:
        print(f"== {p.get('name')} id {p.get('id')} dept {p.get('known_for_department')} | popularity {p.get('popularity')}")
        c = requests.get(f"https://api.themoviedb.org/3/person/{p['id']}/combined_credits",
                         params={"api_key": key}, timeout=30).json()
        for w in sorted(c.get("cast") or [], key=lambda w: -(w.get("vote_count") or 0))[:15]:
            print("   ", w.get("vote_count"), w.get("media_type"), w.get("title") or w.get("name"),
                  "| character:", repr(w.get("character")), "| genres:", w.get("genre_ids"),
                  "| order:", w.get("order"), "| episodes:", w.get("episode_count"))


def show_probe(names):
    """Read-only: for each TV show name, what TMDB says (networks, makers, genres, keywords, cast, votes)."""
    import os
    key = os.environ.get("TMDB_API_KEY", "")
    for name in names:
        kind = "movie" if name.startswith("movie:") else "tv"     # "movie:1443151": that exact film
        if kind == "movie":
            name = ("id:" + name[6:]) if name[6:].isdigit() else name[6:]      # "movie:Ray Gunn": search films
        r = ({"results": [{"id": int(name[3:])}]} if name.startswith("id:") else      # "id:341813": that exact show
             requests.get(f"https://api.themoviedb.org/3/search/{kind}", params={"api_key": key, "query": name}, timeout=30).json())
        for t in (r.get("results") or [])[:1]:
            d = requests.get(f"https://api.themoviedb.org/3/{kind}/{t['id']}", timeout=30, params={
                "api_key": key, "append_to_response": "keywords,credits,external_ids,release_dates,watch/providers"}).json()
            print(f"== {d.get('title') or d.get('name')} (tmdb {d.get('id')}, imdb {(d.get('external_ids') or {}).get('imdb_id')})")
            print("   networks:", [n.get("name") for n in d.get("networks") or []])
            print("   made by:", [c.get("name") for c in d.get("production_companies") or []])
            print("   genres:", [g.get("name") for g in d.get("genres") or []], "| type:", d.get("type"))
            print("   seasons:", d.get("number_of_seasons"), "episodes:", d.get("number_of_episodes"),
                  "| first aired:", d.get("first_air_date"), "| votes:", d.get("vote_count"))
            print("   keywords:", [k.get("name") for k in (d.get("keywords") or {}).get("results") or []])
            print("   cast:", [(c.get("name"), c.get("character")) for c in (d.get("credits") or {}).get("cast", [])[:5]])
            os.environ.setdefault("MDBLIST_API_KEY", "not-needed")
            from scrape_to_mdblist import named_subject, famous_doc_person, VOD_FAME_WIKIS
            print("   named after someone in it:", named_subject(d))
            print(f"   famous person it's about or by ({VOD_FAME_WIKIS}+ Wikipedias):", famous_doc_person(d))
            wp = (d.get("watch/providers") or {}).get("results") or {}
            print("   at home now (JustWatch via TMDB):", {c: sorted({k for k in v if k in ("rent", "buy", "flatrate", "ads", "free")})
                                                       for c, v in wp.items()} or "nowhere")
            for c in (d.get("release_dates") or {}).get("results") or []:
                print("   release", c.get("iso_3166_1"), [(r.get("release_date", "")[:10], r.get("type"), r.get("note"))
                                                         for r in c.get("release_dates") or []])
            print("   created by:", [c.get("name") for c in d.get("created_by") or []])
            print("   overview:", (d.get("overview") or "")[:300])


def ratings_probe(items):
    """Read-only: MDBList's ratings (critics and audiences) for these "movie:tt..." / "show:tt..." items."""
    import os
    key = os.environ.get("MDBLIST_API_KEY", "")
    for it in items:
        kind, imdb = it.split(":", 1)
        src = "imdb"
        if imdb.startswith("tmdb:"):                  # show:tmdb:123 looks it up by TMDB id instead
            src, imdb = "tmdb", imdb[5:]
        r = requests.get(f"https://api.mdblist.com/{src}/{kind}/{imdb}", params={"apikey": key}, timeout=30)
        d = r.json() if r.status_code == 200 else {}
        print(f"== {d.get('title')} ({imdb}, {kind}) status {r.status_code} | released {d.get('released')}"
              f" | score {d.get('score')} | reviews {d.get('reviews')}")
        for x in d.get("ratings") or []:
            if x.get("value") is not None or x.get("votes"):
                print(f"    {x.get('source')}: value {x.get('value')} score {x.get('score')} votes {x.get('votes')}")
        print("    ids:", d.get("ids"))
        print("    other keys:", sorted(k for k in d if k not in ("ratings", "description", "trailer", "keywords",
                                                                   "production_companies", "genres", "streams")))


def trakt_probe(ids):
    """Read-only: Trakt's most anticipated shows and films (how many people list them before release), and the
    stats of these IMDb ids ("show:tt..." / "movie:tt...")."""
    import os
    h = {"trakt-api-version": "2", "trakt-api-key": os.environ.get("TRAKT_CLIENT_ID", ""), "Content-Type": "application/json"}
    for kind in ("shows", "movies"):
        r = requests.get(f"https://api.trakt.tv/{kind}/anticipated", params={"limit": 40, "extended": "full"},
                         headers=h, timeout=30)
        print(f"== anticipated {kind}: status {r.status_code}")
        for x in (r.json() if r.status_code == 200 else []):
            t = x.get("show") or x.get("movie") or {}
            print(f"   {x.get('list_count'):>6} lists | {t.get('title')} ({t.get('year')}) | "
                  f"{t.get('first_aired') or t.get('released')} | {t.get('network') or ''} | {(t.get('ids') or {}).get('imdb')}")
    for it in ids:
        kind, imdb = it.split(":", 1)
        r = requests.get(f"https://api.trakt.tv/{kind}s/{imdb}/stats", headers=h, timeout=30)
        print(f"== stats {it}: status {r.status_code} {r.text[:300]}")


def main():
    import os
    if os.environ.get("TRAKT_PROBE"):
        return trakt_probe([x.strip() for x in os.environ["TRAKT_PROBE"].split(",") if ":" in x])
    if os.environ.get("RATINGS_PROBE"):
        return ratings_probe([x.strip() for x in os.environ["RATINGS_PROBE"].split(",")])
    if os.environ.get("SHOW_PROBE"):
        return show_probe([n.strip() for n in os.environ["SHOW_PROBE"].split(";")])
    if os.environ.get("PERSON_PROBE"):
        for n in os.environ["PERSON_PROBE"].split(","):
            person_probe(n.strip())
        return
    if os.environ.get("LIST_PROBE") == "1":
        return list_probe()
    if os.environ.get("DISC_PROBE"):
        return disc_probe(os.environ["DISC_PROBE"])
    if os.environ.get("VOD_PROBE") == "1":
        return vod_probe()
    if os.environ.get("DV_PROBE") == "1":
        return dv_probe()
    if os.environ.get("DUMP_ONLY") == "1":
        return dump_pages()
    try:
        real = real_sources()
    except Exception as e:
        print("  real-source check failed:", e)
        real = [("real-source check", f"error: {e}")]
    summary = []
    for name, url in CANDIDATES:
        print("=" * 70)
        print(name)
        print("  ", url)
        best = "FAILED"
        for way, build in WAYS:
            u, hdr = build(url)
            try:
                r = requests.get(u, headers=hdr, timeout=60)
                code, text = r.status_code, r.text
            except Exception as e:
                print(f"  {way}: error {e}")
                continue
            low = text.lower()
            blocked = any(w in low[:3000] for w in BLOCK_WORDS)
            dates = len(DATE_RE.findall(text))
            fourk = low.count("4k")
            has_check = CHECK_TITLE.lower() in low
            print(f"  {way}: status {code} | length {len(text)} | dates {dates} | '4K' x{fourk}"
                  f" | {CHECK_TITLE}: {'YES' if has_check else 'no'}{' | BLOCKED' if blocked else ''}")
            if code == 200 and not blocked and dates >= 5 and best == "FAILED":
                best = f"OK via {way} ({dates} dates{', has ' + CHECK_TITLE if has_check else ''})"
                print("    sample:")
                show(text)
            elif code == 200 and not blocked and has_check and best == "FAILED":
                best = f"READABLE via {way} (has {CHECK_TITLE}, dates in another format)"
                print(f"    sample around {CHECK_TITLE}:")
                lines = [l.strip() for l in text.splitlines() if l.strip()]
                i = next(n for n, l in enumerate(lines) if CHECK_TITLE.lower() in l.lower())
                for l in lines[max(0, i - 12):i + 12]:
                    print("      |", l[:200])
            time.sleep(3)
        summary.append((name, best))
    print("=" * 70)
    print("SUMMARY - sources the daily update uses (titles found this month)")
    for name, n in real:
        print(f"  {('OK' if isinstance(n, int) and n > 0 else 'PROBLEM'):8} {n!s:>6}  {name}")
    print("SUMMARY - all candidate sites")
    for name, best in summary:
        print(f"  {best:45} {name}")


if __name__ == "__main__":
    main()
