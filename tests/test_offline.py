"""Offline tests: fake JoBlo / blu-ray.com / HD Report / TMDB / MDBList, so nothing real is touched.
Run with:  pytest -q"""
import importlib
import gzip
import json
import os
import re
import zlib
from urllib.parse import quote, unquote
import sys
import datetime as dt

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TODAY = "2026-12-05"


# ---------------------------------------------------------------- fake world
class Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body
        self.text = json.dumps(body)[:200]

    def json(self):
        return self._b

    def raise_for_status(self):
        pass


class World:
    """Everything the script talks to, faked. Edit the attributes in a test, then call run()."""

    def __init__(self, tmp, monkeypatch):
        self.tmp, self.mp = tmp, monkeypatch
        self.joblo = {}            # "YYYY-MM" -> [(date, title)]
        self.calendar = []         # blu-ray.com lines: (title, year, date[, its disc page's HDR line])
        self.disc_hdr = {}         # disc id -> 'Dolby Vision, HDR10' / 'HDR10' / 'SDR' / None (specs not posted)
        self.disc_pages = []       # disc pages read
        self.br_searches = []      # blu-ray.com searches (VOD: already out on disc?)
        self.pmn_posts = []        # physicalmedia.news articles: (date, headline, text)
        self.pmn_searches = []
        self.hdreport = ""         # HD Report page html
        self.tmdb_db = {}          # search title -> dict(kind, imdb, votes, year, lang, anime)
        self.tmdb_down = False
        self.lists = {"1": [], "2": [], "3": [], "4": []}
        self.names = {"1": None, "2": None, "3": None, "4": None}   # filled in run()
        self.have = {"1", "2"}
        self.limit = 10 ** 9
        self.page = None           # set to N: list reads return N items at a time
        self.calls = 0
        self.fixes = {"fixes": {}, "manual_adds": []}
        self.fixes_raw = None      # set to a string to write a broken fixes.json

    # -- fake services
    def _tmdb(self, path, **k):
        if self.tmdb_down:
            raise RuntimeError("TMDB 503")
        q = k.get("query", "")
        if path == "search/person" and hasattr(self, "people"):   # a doc with no cast on TMDB yet: by name
            return {"results": [{"id": zlib.crc32(a.encode()), "name": a} for a in self.people
                                if k["query"].lower() in a.lower()]}
        if path == "search/person":                  # a name looked up: everyone is found
            return {"results": [{"id": zlib.crc32(k["query"].encode()), "name": k["query"]}]}
        if path == "search/collection":
            return {"results": [{"id": n, "name": n + " Collection"} for n in getattr(self, "collections", {}) if n.lower() in q.lower() or q.lower() in n.lower()]}
        if path.startswith("search/"):
            kind = path.split("/")[1]
            hit = self.tmdb_db.get(q)
            if not hit or (hit["kind"] == "tv") != (kind == "tv"):
                return {"results": []}
            if getattr(self, "strict_years", False) and k.get("year") and int(k["year"]) not in (hit["year"], hit.get("rerelease")):
                return {"results": []}          # like TMDB: a year search finds films of that year, or re-released then
            r = {"id": hit["imdb"], "vote_count": hit["votes"], "original_language": hit.get("lang", "en"),
                 "genre_ids": [16] if hit.get("anime") else [],
                 "origin_country": ["JP"] if hit.get("anime") else ["US"]}
            if hit.get("anime"):
                r["original_language"] = "ja"
            name = hit.get("title", q)       # the film's real title, when the search words differ
            if kind == "tv":
                r.update(name=name, first_air_date=f"{hit['year']}-01-01")
            else:
                r.update(title=name, release_date=f"{hit['year']}-01-01")
            return {"results": [r]}
        if path.startswith("collection/"):
            parts = self.collections[path.split("/", 1)[1]]
            return {"parts": [{"id": i, "title": t, "release_date": r, "vote_count": v, "original_language": "en",
                               "genre_ids": []} for t, r, i, v in parts]}
        if path.startswith("person/") and path.endswith("/external_ids"):   # Wikidata id: Q + TMDB person id
            return {"wikidata_id": "Q" + path.split("/")[1]}
        if path.startswith("person/"):               # an actor's films and shows: known ones are in w.stars
            pid = int(path.split("/")[1])
            star = any(zlib.crc32(a.encode()) == pid for a in getattr(self, "stars", set()))
            n_known = 2 if any(zlib.crc32(a.encode()) == pid for a in getattr(self, "two", set())) else 5
            bit = any(zlib.crc32(a.encode()) == pid for a in getattr(self, "bit_parts", set()))
            return {"cast": [{"vote_count": 5000 if (star or bit) and n < n_known else 50, "media_type": "movie",
                              "id": n, "character": "Executive #5" if bit else "Lead", "genre_ids": [18],
                              "order": 30 if bit else 0} for n in range(5)]}
        if path == "discover/tv":                     # TV: shows with an episode in the window
            lo, hi = k["air_date.gte"], k["air_date.lte"]
            return {"results": [{"id": i} for i, v in getattr(self, "tv", {}).items()
                                if any(lo <= dd <= hi for _, dd in v["seasons"]) and not v.get("hidden")],
                    "total_pages": 1}
        if path.startswith("tv/") and "append_to_response" in k:
            tid = path.split("/")[1]
            v = self.tv[tid]
            return {"id": tid, "name": v["name"], "original_language": v.get("lang", "en"),
                    "origin_country": v.get("country", ["US"]),
                    "networks": [{"name": v.get("network", "Netflix")}], "vote_count": v.get("votes", 0),
                    "genres": [{"id": g} for g in v.get("genres", [])],
                    "seasons": [{"season_number": n, "air_date": dd} for n, dd in v["seasons"]],
                    "external_ids": {"imdb_id": v.get("imdb", "tt9" + tid)},
                    "keywords": {"results": [{"name": x} for x in v.get("keywords", [])]},
                    "overview": v.get("overview", ""),
                    "credits": {"cast": [{"id": zlib.crc32(c.encode()), "name": c, "character": v.get("role", "")}
                                         for c in v.get("cast", [])]}}
        if path == "discover/movie":                  # VOD: films with a US digital date in the window
            lo, hi = k["release_date.gte"], k["release_date.lte"]
            hits = [m for m, v in getattr(self, "vod", {}).items()
                    if any(lo <= dd <= hi for dd in v["digital"] + list(v.get("abroad", {}).values())) and v["votes"] >= k.get("vote_count.gte", 0)
                    and (k.get("with_original_language") in (None, v.get("lang", "en")))]
            if k.get("with_companies"):                # by studio: no vote minimum
                hits = [m for m, v in getattr(self, "vod", {}).items() if v.get("makers")
                        and any(lo <= dd <= hi for dd in v["digital"])]
            if k.get("with_watch_providers"):          # by streaming service: no vote minimum
                hits = [m for m, v in getattr(self, "vod", {}).items() if v.get("on")
                        and any(lo <= dd <= hi for dd in v["digital"] + list(v.get("abroad", {}).values()))]
            hits = [m for m in hits if not getattr(self, "vod", {})[m].get("hidden")]   # TMDB's search missed it
            return {"results": [{"id": m} for m in hits], "total_pages": 1}
        if path.startswith("movie/") and "append_to_response" in k:
            v = getattr(self, "vod", {})[path.split("/")[1]]
            rd = [{"type": 4, "release_date": dd + "T00:00:00.000Z", "note": v.get("note", "")} for dd in v["digital"]]
            rd += [{"type": 3, "release_date": "2026-01-01T00:00:00.000Z"}] if v.get("cinema", True) else []
            rd += [{"type": 2, "release_date": v["limited"] + "T00:00:00.000Z"}] if v.get("limited") else []
            res = [{"iso_3166_1": "US", "release_dates": rd}]
            res += [{"iso_3166_1": c, "release_dates": [{"type": 4, "release_date": dd + "T00:00:00.000Z"}]}
                    for c, dd in v.get("abroad", {}).items()]          # e.g. Netflix outside the US
            res += [{"iso_3166_1": c, "release_dates": [{"type": 3, "release_date": dd + "T00:00:00.000Z"}]}
                    for c, dd in v.get("wide_abroad", {}).items()]     # a wide cinema release in another country
            if v.get("aired"):                                          # shown on TV
                res.append({"iso_3166_1": "US", "release_dates": [{"type": 6, "release_date": v["aired"] + "T00:00:00.000Z"}]})
            if v.get("disc"):                                           # out on DVD/Blu-ray
                res.append({"iso_3166_1": "FR", "release_dates": [{"type": 5, "release_date": v["disc"] + "T00:00:00.000Z"}]})
            return {"title": v["title"], "release_date": f"{v.get('year', 2026)}-01-01", "vote_count": v["votes"],
                    "original_language": v.get("lang", "en"), "external_ids": {"imdb_id": path.split("/")[1]},
                    "release_dates": {"results": res},
                    "genres": ([{"id": 99}] if v.get("doc") else []) + ([{"id": 80}] if v.get("crime") else [])
                              + ([{"id": 16}] if v.get("anime") else []),
                    "keywords": {"keywords": [{"name": "stand-up comedy"}] if v.get("standup") else
                                 [{"name": k} for k in v.get("keywords", [])]},
                    "runtime": v.get("runtime", 100), "origin_country": [v.get("country", "US")],
                    "credits": {"cast": [{"id": zlib.crc32(a.encode()), "name": a} for a in v.get("cast", [])],
                                "crew": [{"id": zlib.crc32(a.encode()), "name": a, "job": "Director"}
                                         for a in v.get("directors", [])]},
                    "production_companies": ([{"name": v["on"]}] if v.get("on") and v.get("original", True) else [])
                                            + [{"name": n} for n in v.get("makers", [])]}
        if path.endswith("external_ids"):
            return {"imdb_id": path.split("/")[1]}
        if path.endswith("release_dates"):
            mid = path.split("/")[1]
            note = "4K Ultra HD" if self.tmdb_db.get("_has4k_" + mid) else "Blu-ray"
            return {"results": [{"iso_3166_1": "US", "release_dates": [{"type": 5, "note": note}]}]}
        return {}

    def _fetch(self, url, headers=None, timeout=60):
        if "blu-ray.com/movies/releasedates" in url:
            y, m = int(url.split("year=")[1].split("&")[0]), int(url.split("month=")[1].split("&")[0])
            country = url.split("country=")[1] if "country=" in url else None   # another country's calendar
            lines = []
            for t, yr, d, *hdr in (getattr(self, "world", {}).get(country, []) if country else self.calendar):
                d = dt.date.fromisoformat(d)
                if (d.year, d.month) == (y, m):
                    did = zlib.crc32(f"{t}|{d}".encode())       # a disc id, like blu-ray.com's
                    self.disc_hdr[str(did)] = hdr[0] if hdr else None
                    lines.append("movies[1] = {id: %d, title: '%s', title_keywords: '%s', year: '%s', releasedate: '%s'};"
                                 % (did, t.replace("'", "\\'"), re.sub(r"\W+", "-", t), yr, d.strftime("%B %d, %Y")))
            return 200, "\n".join(lines)
        if "blu-ray.com/search/" in url:                     # its search: films in w.vod with a `bluray` date
            self.br_searches.append(url)
            q = url.split("quicksearch_keyword=")[1].split("&")[0]
            return 200, "".join(f'<a class="hoverlink" href="https://www.blu-ray.com/movies/X-Blu-ray/{900000 + n}/" '
                                f'title="{v["title"]} ({v.get("year", 2026)})">'
                                for n, v in enumerate((getattr(self, "vod", None) or {}).values())
                                if v.get("bluray") and quote(v["title"]) == q)
        m = re.search(r"blu-ray\.com/movies/X-Blu-ray/(9\d{5})/$", url)
        if m:                                                 # its page for one of those discs
            v = list(self.vod.values())[int(m.group(1)) - 900000]
            return 200, f'<meta name="description" content="X Blu-ray Release Date {dt.date.fromisoformat(v["bluray"]).strftime("%B %d, %Y")}. Blu-ray">'
        if re.search(r"blu-ray\.com/movies/.+-Blu-ray/\d+/$", url):     # a disc page: its spec line
            self.disc_pages.append(url)
            hdr = self.disc_hdr.get(url.rstrip("/").rsplit("/", 1)[1])
            if hdr is None:
                return 200, "<h3>Video</h3>Codec: HEVC / H.265<br>Specs not posted yet"
            return 200, ("<h3>Video</h3>Codec: HEVC / H.265<br>Resolution: Native 4K (2160p)<br>"
                         + (f"HDR: {hdr}<br>" if hdr != "SDR" else "") + "Aspect ratio: 2.39:1<br><h3>Audio</h3>")
        if "blu-ray.com/digital/releasedates" in url:        # its digital calendar: (title, year, date)
            y, m = int(url.split("year=")[1].split("&")[0]), int(url.split("month=")[1])
            return 200, "\n".join("movies[1] = {id: 1, title: '%s', year: '%s', releasedate: '%s'};"
                                  % (t, yr, dt.date.fromisoformat(dd).strftime("%B %d, %Y"))
                                  for t, yr, dd in getattr(self, "digital", [])
                                  if (dt.date.fromisoformat(dd).year, dt.date.fromisoformat(dd).month) == (y, m))
        if "wikipedia.org" in url and getattr(self, "wiki_down", False):
            return 429, ""
        if "en.wikipedia.org/api/rest_v1/page/summary/" in url:      # Wikipedia: names in w.famous have pages
            name = unquote(url.rsplit("/", 1)[1]).replace("_", " ")
            if name not in getattr(self, "famous", {}):
                return 404, "{}"
            return 200, json.dumps({"type": "standard", "titles": {"canonical": name.replace(" ", "_")}})
        if "wikimedia.org/api/rest_v1/metrics/pageviews" in url:     # their views: a year in one month
            name = unquote(url.split("/user/")[1].split("/")[0]).replace("_", " ")
            return 200, json.dumps({"items": [{"views": self.famous.get(name, 0)}]})
        if "hd-report.com/?p=" in url:
            return 200, self.hdreport
        if "physicalmedia.news/wp-json/wp/v2/posts" in url:       # its article search
            self.pmn_searches.append(url)
            return 200, json.dumps([{"date": dd + "T09:00:00", "link": "https://physicalmedia.news/news/x/",
                                     "title": {"rendered": head}, "content": {"rendered": body}}
                                    for dd, head, body in self.pmn_posts])
        if "physicalmedia.news" in url:
            return 200, getattr(self, "pmn", "")
        return None, "offline"

    def _get(self, url, params=None, timeout=None, **k):
        if "datasets.imdbws.com" in url:              # IMDb's public ratings file (not an MDBList call)
            if getattr(self, "imdb_down", False):
                raise RuntimeError("IMDb down")
            rows = ["tconst\taverageRating\tnumVotes"] + [f"{m}\t{v.get('rating', 7.5)}\t{v['votes']}" for m, v in (getattr(self, "vod", None) or {}).items()]
            rows += [f"tt9{i}\t8.0\t{v['imdb_votes']}" for i, v in getattr(self, "tv", {}).items() if v.get("imdb_votes")]
            rows += [f"{m}\t7.0\t{n}" for m, n in getattr(self, "imdb", {}).items()]   # disc titles' IMDb votes
            r = Resp(200, {})
            r.content = gzip.compress("\n".join(rows).encode())
            return r
        if "wikidata.org" in url:                    # how many Wikipedias have an article on a person (w.fame)
            q = params["ids"]
            n = next((v for a, v in getattr(self, "fame", {}).items() if f"Q{zlib.crc32(a.encode())}" == q), 3)
            return Resp(200, {"entities": {q: {"sitelinks": {f"{chr(97 + i % 26)}{chr(97 + i // 26)}wiki": {} for i in range(n)} | {"commonswiki": {}}}}})
        if "api.trakt.tv" in url:                    # Trakt: how many lists a title is on (not an MDBList call)
            self.trakt_asked = getattr(self, "trakt_asked", []) + [url.split("/")[-2]]
            return Resp(200, {"lists": getattr(self, "trakt", {}).get(url.split("/")[-2], 0)})
        self.calls += 1
        if self.calls > self.limit:
            return Resp(429, {"error": "Daily API limit exceeded"})
        if "/tmdb/movie/" in url or "/tmdb/show/" in url:   # MDBList looked up by TMDB id
            known = url.rsplit("/", 1)[1] in getattr(self, "mdb_tmdb_known", set())
            return Resp(200, {"title": "x", "ids": {"imdb": None}}) if known else Resp(404, {})
        if "/imdb/movie/" in url or "/imdb/show/" in url:   # MDBList's own title and ratings for one title
            i = url.rsplit("/", 1)[1]
            t = getattr(self, "mdb_titles", {}).get(i)
            c = getattr(self, "critics", {}).get(i)
            if not t and c is None:
                return Resp(404, {})
            return Resp(200, {"title": t, "ratings": [{"source": "tomatoes", "value": 90, "votes": c or 0},
                                                      {"source": "imdb", "value": 7, "votes": 500}]})
        if url.endswith("/lists/user"):
            return Resp(200, [{"id": int(i), "name": self.names[i]} for i in sorted(self.have)])
        lid = url.split("/lists/")[1].split("/")[0]
        items = self.lists[lid]
        if self.page:                                  # MDBList giving a long list a page at a time
            off = int((params or {}).get("offset") or 0)
            items = items[off:off + self.page]
        row = lambda x: ({"imdb_id": None, "ids": {"imdb": None, "tmdb": int(x[5:])}} if x.startswith("tmdb:")
                         else {"imdb_id": x})
        return Resp(200, {"movies": [row(x) for t, x in items if t == "movie"],
                          "shows": [row(x) for t, x in items if t == "show"]})

    def _post(self, url, params=None, json=None, timeout=None):
        self.calls += 1
        if self.calls > self.limit:
            return Resp(429, {"error": "Daily API limit exceeded"})
        assert not (url.endswith("/add") and json["movies"] and json["shows"]), "films and shows mixed in one add"
        lid = url.split("/lists/")[1].split("/")[0]
        key = lambda m: m.get("imdb") or f'tmdb:{m["tmdb"]}'
        items = [("movie", key(m)) for m in json["movies"]] + [("show", key(m)) for m in json["shows"]]
        if url.endswith("/add"):
            self.adds = getattr(self, "adds", 0) + 1
            unknown = [x for x in items if x[1] in getattr(self, "mdb_unknown", ())]
            if unknown:
                self.lists[lid] += [x for x in items if x not in unknown and x not in self.lists[lid]]
                return Resp(200, {"added": {"movies": len(items) - len(unknown)},
                                  "not_found": {"movies": len(unknown), "shows": 0}})
            items = [x for x in items if x[1] not in getattr(self, "mdb_unknown", ())]   # MDBList: "not_found"
            self.lists[lid] += [x for x in items if x not in self.lists[lid]]
        else:
            self.lists[lid] = [x for x in self.lists[lid] if x not in items]
        return Resp(200, {"ok": True})

    # -- run the script once
    def run(self, today=TODAY, **env):
        self.mp.chdir(self.tmp)
        base = {"TMDB_API_KEY": "x", "MDBLIST_API_KEY": "x", "ADD_DELAY": "0", "TODAY": today,
                "LOOKAHEAD_DAYS": "7",     # the window's mechanics, as written (the real default is 2: the day before)
                "GITHUB_STEP_SUMMARY": str(self.tmp / "summary.md")}
        for k, v in {**base, **env}.items():
            self.mp.setenv(k, v)
        if self.fixes_raw is not None:
            (self.tmp / "fixes.json").write_text(self.fixes_raw)
        else:
            (self.tmp / "fixes.json").write_text(json.dumps(self.fixes))
        if (self.tmp / "summary.md").exists():
            (self.tmp / "summary.md").unlink()
        import scrape_to_mdblist as s
        s = importlib.reload(s)
        self.s = s
        self.names = {"1": s.LIST_NAME, "2": s.BD_LIST_NAME, "3": s.ARCHIVE_LIST_NAME, "4": s.VOD_LIST_NAME}
        self.calls = 0
        self.mp.setattr(s.time, "sleep", lambda *_: None)
        self.mp.setattr(s, "tmdb", self._tmdb)
        self.mp.setattr(s, "fetch", self._fetch)
        self.mp.setattr(s, "scrape_month", lambda y, u: self.joblo.get(u.split("new-movies/")[1][:7].replace("/", "-"), []))
        self.mp.setattr(s.requests, "get", self._get)
        self.mp.setattr(s.requests, "post", self._post)
        if getattr(self, "run_hook", None):
            self.run_hook(s)
        self.exit = None
        try:
            s.main()
        except SystemExit as e:
            self.exit = str(e)
        return self

    @property
    def cache(self):
        return json.loads((self.tmp / "cache.json").read_text())

    @property
    def summary(self):
        p = self.tmp / "summary.md"
        return p.read_text() if p.exists() else ""

    def ids(self, lid):
        return [x for t, x in self.lists[lid]]


def movie(imdb, votes=50000, year=2025, lang="en", anime=False):
    return {"kind": "movie", "imdb": imdb, "votes": votes, "year": year, "lang": lang, "anime": anime}


def show(imdb, votes=50000, year=2019, lang="en"):
    return {"kind": "tv", "imdb": imdb, "votes": votes, "year": year, "lang": lang}


@pytest.fixture
def w(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def d(day, month=12, year=2026):
    return dt.date(year, month, day)


# ---------------------------------------------------------------- 4K list
def test_first_run_fills_list_newest_first_and_second_run_is_free(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(8), "Jerry Maguire (4K)"), (d(3), "Heat (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Jerry Maguire": movie("tt2"), "Heat": movie("tt3")}
    w.run()
    assert w.exit is None
    assert w.ids("1") == ["tt2", "tt3", "tt1"]
    w.run()
    assert w.calls == 0


def test_many_titles_use_few_calls_and_resume_after_limit(w):
    w.joblo["2026-12"] = [(d(1 + i % 11), f"Film {i} (4K)") for i in range(300)]
    w.tmdb_db = {f"Film {i}": movie(f"tt{i:05d}") for i in range(300)}
    w.limit = 4
    w.run()
    assert "limit" in w.exit.lower()
    w.limit = 10 ** 9
    w.run()
    assert w.exit is None and len(w.ids("1")) == 300
    dates = [w.cache[f"Film {int(i[2:])} (4K)"]["date"] for i in w.ids("1")]
    assert dates == sorted(dates, reverse=True)


def test_stale_list_without_cache_is_rebuilt(w):
    w.lists["1"] = [("movie", "ttOLD1"), ("movie", "ttOLD2")]
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.run()
    assert w.ids("1") == ["tt1"]


def test_tmdb_down_never_touches_the_list(w):
    w.lists["1"] = [("movie", "ttKEEP")]
    w.joblo["2026-12"] = [(d(1), f"Film {i} (4K)") for i in range(20)]
    w.tmdb_down = True
    w.run()
    assert "TMDB failed" in w.exit
    assert w.ids("1") == ["ttKEEP"]


def test_joblo_blocked_uses_backup_sources(w):
    w.calendar = [("Alien 4K", "1979", "2026-12-01")]
    w.tmdb_db = {"Alien": movie("tt1", year=1979)}
    w.run()
    assert w.exit is None and w.ids("1") == ["tt1"]
    assert "JoBlo couldn't be read at all" in w.summary


def test_joblo_blocked_is_only_an_alert_after_two_weeks_in_a_row(w):
    w.calendar = [("Alien 4K", "1979", "2026-12-01")]
    w.tmdb_db = {"Alien": movie("tt1", year=1979)}
    attention = lambda: "".join(l for l in (w.tmp / "attention.md").read_text().splitlines(True) if "JoBlo" in l)
    w.run(today="2026-12-05")
    assert attention() == ""                                   # blocked today: a note, no alert
    w.run(today="2026-12-17")
    assert attention() == ""                                   # day 13
    w.run(today="2026-12-18")
    assert "JoBlo hasn't been readable at all since 2026-12-05" in attention()
    first = attention()
    w.run(today="2026-12-19")
    assert attention() == first                                # same words next day: the alert isn't re-sent
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.run(today="2026-12-20")                                  # readable again: the count starts over
    w.joblo = {}
    w.run(today="2026-12-21")
    assert attention() == ""


def test_a_backup_site_giving_nothing_three_runs_in_a_row_is_an_alert(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Heat": movie("tt2", year=1995)}
    w.calendar = [("Heat 4K", "1995", "2026-12-02")]
    w.hdreport = "nothing useful"                              # HD Report's page changed: it finds nothing
    attention = lambda: (w.tmp / "attention.md").read_text()
    w.run(today="2026-12-05")
    w.run(today="2026-12-06")
    assert "hd-report" not in attention()
    w.run(today="2026-12-07")
    assert "hd-report has given no releases since 2026-12-05" in attention()
    first = attention()
    w.run(today="2026-12-08")
    assert attention() == first                                # same words next day: the alert isn't re-sent
    assert "blu-ray.com has given" not in attention()


def test_latest_4k_is_first_time_4k_releases_only(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Heat 4K", "1995", "2019-05-14"),                     # Heat was first on 4K in 2019
                  ("Delayed 4K", "2001", "2025-12-20"),                  # announced for Dec 2025, slipped to Jan
                  ("Euphoria: Season One 4K", "2019", "2023-03-07")]
    w.joblo["2026-03"] = [(d(3, 3), "Alien (4K)")]
    w.joblo["2026-01"] = [(d(10, 1), "Delayed (4K)")]
    w.joblo["2026-12"] = [(d(1), "Heat (4K) (Steelbook)"), (d(2), "Alien (4K) (Steelbook)"),
                          (d(3), "Euphoria: Season Two (4K)"), (d(4), "Brand New (4K)")]
    w.tmdb_db = {"Heat": movie("ttH", year=1995), "Alien": movie("ttA", year=1979), "Delayed": movie("ttD", year=2001),
                 "Euphoria": show("ttE"), "Brand New": movie("ttN", year=2026)}
    w.run()
    latest = w.ids("1")
    assert "ttH" not in latest                       # a Steelbook re-issue of a 2019 4K: left out...
    assert "ttH" in w.ids("3")                       # ...it belongs to the all-time list (first on 4K in 2019)
    assert latest.count("ttA") == 1
    assert "| 2026-03-03 | Alien (4K) |" in w.summary          # listed once, at its first 4K release (March)
    assert "Alien (4K) (Steelbook)" not in w.summary.split("Full 4K list")[1].split("</details>")[0]
    assert "ttE" in latest and "ttN" in latest and "ttD" in latest   # TV seasons, new films, a slipped date: kept
    assert "1 × re-issue of an earlier 4K release" in w.summary
    assert "| TMDB votes |" in w.summary and "| 50,000 |" in w.summary      # votes shown in the full lists
    assert ("Heat (4K) (Steelbook)", "2019-05-14") in w.s.REPORT["reissue"]   # named in the simulation report


def test_plain_new_4k_release_of_an_old_4k_film_is_listed(w):
    w.calendar = [("Heat 4K", "1995", "2019-05-14"), ("The Thing 4K", "1982", "2021-09-07"),
                  ("Jaws 4K", "1975", "2020-06-02"), ("Spielberg Pair 4K", "", "2026-12-04")]
    w.joblo["2026-12"] = [(d(1), "Heat (4K) (Steelbook)"), (d(2), "The Thing (4K)"),
                          (d(3), "Jaws - 50th Anniversary (4K)")]
    w.fixes["fixes"] = {"[blu-ray.com 4K] Spielberg Pair 4K": {"films": ["Jaws", "Heat"]}}
    w.tmdb_db = {"Heat": movie("ttH", year=1995), "The Thing": movie("ttT", year=1982),
                 "Jaws": movie("ttJ", year=1975)}
    w.run()
    assert "ttT" not in w.ids("1")                    # by default only first-time 4K: a plain re-release is left out
    w.run(NEW_EDITIONS="1")                           # switched on, a plain new 4K release is listed
    latest = w.ids("1")
    assert "ttT" in latest                            # a plain new 4K release (new label, new scan): listed
    assert "ttH" not in latest and "ttJ" not in latest   # Steelbook, anniversary, box set: left out
    assert "| 2026-12-02 | The Thing (4K) |" in w.summary


def test_a_site_reordering_one_day_s_releases_never_rebuilds_a_list(w):
    w.calendar = [("Alpha 4K", "2026", "2026-12-01"), ("Bravo 4K", "2026", "2026-12-01"), ("Charlie 4K", "2026", "2026-12-01"),
                  ("Delta", "2026", "2026-12-02"), ("Echo", "2026", "2026-12-02")]
    w.tmdb_db = {n: movie("tt" + n, year=2026) for n in ("Alpha", "Bravo", "Charlie", "Delta", "Echo")}
    w.run()
    first_4k, first_bd = w.ids("1"), w.ids("2")
    w.calendar.reverse()                                   # same releases, the site lists each day the other way round
    w.run()
    assert w.calls == 0                                    # nothing changed, so MDBList isn't called at all
    assert w.ids("1") == first_4k and w.ids("2") == first_bd


def test_a_re_release_that_adds_dolby_vision_is_listed_at_its_own_date(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Heat 4K", "1995", "2019-05-14", "HDR10"),                    # first 4K: HDR10 only
                  ("Heat 4K SteelBook", "1995", "2026-12-01", "Dolby Vision, HDR10"),   # new disc adds Dolby Vision
                  ("Alien 4K", "1979", "2019-04-23", "Dolby Vision, HDR10"),     # first 4K already had it
                  ("Alien 4K", "1979", "2026-12-02", "Dolby Vision, HDR10"),
                  ("Jaws 4K", "1975", "2020-06-02", "HDR10"),
                  ("Jaws 4K", "1975", "2026-12-03", "HDR10"),                    # the same HDR10 again
                  ("Fargo 4K", "1996", "2021-11-09"),                            # earlier disc: specs not known
                  ("Fargo 4K", "1996", "2026-12-04", "Dolby Vision, HDR10"),
                  ("The Thing 4K", "1982", "2026-12-04", "Dolby Vision, HDR10"),   # its first 4K: listed as usual
                  ("Hook 4K", "1991", "2018-10-09", "HDR10"),
                  ("Hook 4K", "1991", "2026-11-17", "Dolby Vision, HDR10")]   # JoBlo lists it too, TMDB says 1992
    w.joblo["2026-11"] = [(d(17, 11), "Hook (4K)")]
    w.tmdb_db = {"Heat": movie("ttH", year=1995), "Alien": movie("ttA", year=1979), "Jaws": movie("ttJ", year=1975),
                 "Fargo": movie("ttF", year=1996), "The Thing": movie("ttT", year=1982),
                 "Hook": movie("ttK", year=1992)}
    w.run(today="2026-12-05")
    assert "ttH" not in w.ids("1") and "ttH" not in w.ids("3")   # out on Dec 1: waits a week, in neither 4K list
    assert "Re-release waiting: **[blu-ray.com] Heat (1995)**" in w.summary and "goes in on 2026-12-08" in w.summary
    assert "1 × upgraded re-release (Dolby Vision or a new restoration), goes in a week after its release" in w.summary
    assert not (w.tmp / "cache.json.tmp").exists()        # the cache is written whole, then swapped in
    w.run(today="2026-12-08")
    latest = w.ids("1")
    assert "ttH" in latest                               # HDR10 -> Dolby Vision: a real upgrade, even as a Steelbook
    assert ("| 2026-12-01 | [blu-ray.com] Heat (1995) — *re-release: adds Dolby Vision (first on 4K 2019-05-14, "
            "HDR10 only)* |") in w.summary                # at the new disc's date, marked as a re-release
    assert "- 2026-12-01 — [blu-ray.com] Heat (1995) — *re-release: adds Dolby Vision" in w.summary   # in Added too
    assert "ttH" not in w.ids("3")                       # never in both 4K lists
    assert "ttA" not in latest and "ttJ" not in latest   # already had Dolby Vision / no Dolby Vision: left out
    assert "ttF" not in latest                           # earlier disc's specs unknown: can't tell, left out
    assert "ttT" in latest
    assert "ttK" in latest and "| 2026-11-17 | Hook (4K) — *re-release: adds Dolby Vision" in w.summary   # JoBlo's
    assert "Re-release listed as a real upgrade: **[blu-ray.com] Heat (1995)**" in w.summary
    read = len(w.disc_pages)
    w.run(today="2026-12-08")                            # known answers are kept: only the unknown page is read again
    assert "ttH" in w.ids("1") and len(w.disc_pages) - read == 1
    w.run(today="2026-12-08", DV_UPGRADES="0")           # switched off: first-time 4K only, as before
    assert "ttH" not in w.ids("1")


def test_a_re_release_on_a_new_4k_restoration_is_listed_only_if_the_announcement_says_so(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Enemy at the Gates 4K", "2001", "2019-05-07", "HDR10"),
                  ("Enemy at the Gates 4K", "2001", "2026-08-25", "HDR10"),        # no Dolby Vision added...
                  ("My Bloody Valentine 4K", "1981", "2020-02-11", "Dolby Vision, HDR10"),
                  ("My Bloody Valentine 4K SteelBook", "1981", "2026-11-10", "Dolby Vision, HDR10"),
                  ("The Ghost and the Darkness 4K", "1996", "2021-03-02", "HDR10"),
                  ("The Ghost and the Darkness 4K", "1996", "2026-11-03", "HDR10"),
                  ("Jaws 4K", "1975", "2020-06-02", "HDR10"), ("Jaws 4K", "1975", "2026-11-17", "HDR10")]
    w.pmn_posts = [
        ("2026-06-17", "Enemy at the Gates Gets a New 4K Restoration From Paramount for Its 25th Anniversary",
         "<p>Paramount brings Enemy at the Gates (2001) on 4K UHD + Blu-ray in August. The 2-disc set is built on a "
         "new 4K restoration struck from the original camera negative.</p>"),          # ...but a new restoration
        ("2026-09-01", "The uncut My Bloody Valentine is on 4K UHD SteelBook",
         "<p>My Bloody Valentine (1981), with the uncut version in a 4K restoration in Dolby Vision. The SteelBook is "
         "the only new part, so a collector who owns the Collector's Edition already has the restoration.</p>"),
         ("2026-09-20", "The Ghost and the Darkness makes its UK 4K debut",
         "<p>The Ghost and the Darkness (1996) on 4K UHD, with a new 1080p master from a 4K scan on the Blu-ray.</p>"),
        ("2026-09-02", "Steven Spielberg: The Spotlight Collection 4K UHD SteelBook Set",
         "<p>Jaws (1975) and more, each with a new 4K restoration.</p>")]          # not Jaws' own announcement
    w.calendar += [("Heat 4K", "1995", "2019-05-14", "HDR10"), ("Heat 4K", "1995", "2026-11-03", "HDR10")]
    w.pmn_posts.append(("2026-09-03", "Wheatley's Kill List (1995 cut) gets a new 4K restoration",   # 'heat' inside a word
                        "<p>Kill List (1995) on 4K UHD with a new 4K restoration.</p>"))
    w.tmdb_db = {"Heat": movie("ttH", year=1995), "Enemy at the Gates": movie("ttE", year=2001), "My Bloody Valentine": movie("ttV", year=1981),
                 "The Ghost and the Darkness": movie("ttG", year=1996), "Jaws": movie("ttJ", year=1975)}
    w.run(today="2026-12-05")
    latest = w.ids("1")
    assert "ttE" in latest                                  # a new 4K restoration of a film already on 4K
    assert "| 2026-08-25 | [blu-ray.com] Enemy at the Gates (2001) — *re-release: has a new 4K restoration" in w.summary
    assert "new 4K restoration" in w.summary
    assert "ttV" not in latest                              # "already has the restoration": the same one again
    assert "ttG" not in latest                              # a new 1080p master from a 4K scan isn't a new 4K one
    assert "ttJ" not in latest                              # the article is about a box set, not Jaws' own disc
    assert "ttH" not in latest                              # 'Wheatley' isn't 'Heat': whole words only
    searched = len(w.pmn_searches)
    w.run(today="2026-12-05")                               # answers are kept: only Jaws (no article of its own
    assert w.pmn_searches[searched:] == [w.pmn_searches[-1]] and "Jaws" in w.pmn_searches[-1]   # yet) is asked again
    assert "ttE" in w.ids("1")
    w.run(today="2026-12-20")                               # a month after its release with no article: settled
    w.run(today="2026-12-21")
    assert not any("Jaws" in u for u in w.pmn_searches[searched + 2:])
    w.run(today="2026-12-05", RESTORATION_UPGRADES="0")
    assert "ttE" not in w.ids("1")


def test_dolby_vision_page_reader(w):
    w.run()
    s, cache = w.s, {}
    for hdr, want in [("Dolby Vision, HDR10", True), ("HDR10", False), ("HDR10+, HDR10", False), ("SDR", False),
                      (None, None)]:
        w.disc_hdr["7"] = hdr
        assert s.disc_dolby_vision(cache, "2026-12-01|7|X-4K", [5]) is want, hdr
        cache.clear()
    assert s.disc_dolby_vision({}, "2026-12-01|7|X-4K", [0]) is None      # page limit reached: asked next run
    # a disc delayed from March to December is one disc, not an earlier 4K release of the film
    s.DISCS.clear()
    s.DISCS["film2000"] = {"2018-01-09|1|Film-4K", "2026-03-03|2|Film-4K", "2026-12-01|2|Film-4K"}
    cache = {s.DV_KEY: {"1": False, "2": True}}
    assert s.dv_upgrade(cache, {"date": "2026-12-01"}, {"film2000"}, "2018-01-09", [0])


def test_steelbook_stays_out_on_a_day_blu_ray_com_is_down_and_new_release_ages_out_at_first_date(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Heat 4K", "1995", "2019-05-14"), ("Fresh Cut 4K SteelBook", "1999", "2026-12-02"),
                  ("Fresh Cut 4K", "1999", "2018-03-06"), ("The Thing 4K", "1982", "2021-09-07"),
                  ("The Thing 4K", "1982", "2026-12-03")]
    w.tmdb_db = {"Heat": movie("ttH", year=1995), "Fresh Cut": movie("ttF", year=1999),
                 "The Thing": movie("ttT", year=1982)}
    w.run(NEW_EDITIONS="1")
    assert "ttF" not in w.ids("1") and "ttT" in w.ids("1")
    w.calendar = []                                       # blu-ray.com down: its titles from last time are used
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db["Alien"] = movie("ttA", year=1979)
    w.run(today="2026-12-06", NEW_EDITIONS="1")
    assert "ttF" not in w.ids("1") and "ttT" in w.ids("1")   # the Steelbook is still known as one
    w.calendar = [("The Thing 4K", "1982", "2026-12-03"), ("Next Year 4K", "2027", "2028-01-04"),
                  ("Also New 4K", "2027", "2028-01-03")]
    w.tmdb_db.update({"Next Year": movie("ttN1", year=2027), "Also New": movie("ttN2", year=2027)})
    w.run(today="2028-01-04", NEW_EDITIONS="1")                             # long after: The Thing moves to the all-time list...
    assert "ttT" not in w.ids("1") and "ttT" in w.ids("3")
    assert "2021-09-07 — [blu-ray.com] The Thing (1982)" in w.summary     # ...at its first 4K date


def test_a_title_joblo_lists_in_two_months_keeps_its_date_when_one_month_is_refused(w):
    w.joblo["2026-09"] = [(d(15, 9), "Masters (4K)"), (d(16, 9), "Other (4K)")]
    w.joblo["2026-10"] = [(d(20, 10), "Masters (4K)")]
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Masters": movie("ttM", year=2026), "Other": movie("ttO", year=2026), "Alien": movie("ttA")}
    w.run()
    first = w.ids("1")
    assert "| 2026-09-15 | Masters (4K) |" in w.summary
    w.joblo["2026-09"] = []                                     # JoBlo refuses September today
    w.run(today="2026-12-06")
    assert w.ids("1") == first and "| 2026-09-15 | Masters (4K) |" in w.summary   # same date, nothing rebuilt
    assert "status: same" in w.summary.split("### 4K list")[1].split("###")[0]


def test_box_set_of_films_already_on_4k_in_another_language_is_not_first_time(w):
    w.calendar = [("For a Few Dollars More 4K", "1965", "2022-05-31"),          # left out: Italian
                  ("Leone Set 4K", "1964", "2026-12-01")]
    w.joblo["2026-12"] = [(d(2), "Alien (4K)")]
    w.fixes["fixes"] = {"[blu-ray.com] Leone Set (1964)": {"films": [{"search": "For a Few Dollars More", "year": 1965},
                                                                     {"search": "New One", "year": 1966}]}}
    w.tmdb_db = {"For a Few Dollars More": movie("ttF", year=1965, lang="it"), "Alien": movie("ttA"),
                 "New One": movie("ttN", year=1966, lang="it")}
    w.run()
    assert "ttF" not in w.ids("1") and "ttA" in w.ids("1")   # already on 4K in 2022: not a first-time 4K
    assert "ttN" in w.ids("1")                               # never on 4K before: a first-time 4K


def test_a_passing_mdblist_hiccup_is_tried_again(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Heat (4K)")]
    w.tmdb_db = {"Alien": movie("ttA"), "Heat": movie("ttH")}
    hiccups = [502]

    def hook(s):
        real = s.requests.post

        def post(url, *a, **k):
            if hiccups:
                return Resp(hiccups.pop(), {"error": "Bad gateway"})
            return real(url, *a, **k)
        w.mp.setattr(s.requests, "post", post)
    w.run_hook = hook
    w.run()
    assert w.exit is None and set(w.ids("1")) == {"ttA", "ttH"}     # tried again, finished
    w.joblo["2026-12"].append((d(3), "Brand New (4K)"))
    w.tmdb_db["Brand New"] = movie("ttN", year=2026)
    looked = []

    def hook2(s):
        real = s.requests.get

        def get(url, *a, **k):
            if url.endswith("/lists/user") and not looked:
                looked.append(1)
                return Resp(503, {"error": "Service unavailable"})
            return real(url, *a, **k)
        w.mp.setattr(s.requests, "get", get)
    w.run_hook = hook2
    w.run(today="2026-12-06")
    assert w.exit is None and "ttN" in w.ids("1")                     # the list lookup too


def test_all_time_list_has_each_film_at_its_first_4k_release(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Jurassic Park 4K", "1993", "2018-05-22"), ("Jurassic Trilogy 4K Steelbook", "1993", "2025-06-17"),
                  ("Heat 4K", "1995", "2022-08-09")]
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.fixes["fixes"] = {"[blu-ray.com] Jurassic Trilogy (1993)": {"films": ["Jurassic Park", "Heat"]}}
    w.tmdb_db = {"Jurassic Park": movie("ttJ", year=1993), "Heat": movie("ttH", year=1995), "Alien": movie("ttA")}
    w.run()
    assert "2018-05-22 — [blu-ray.com] Jurassic Park (1993)" in w.summary        # not at the 2025 Steelbook
    assert "2022-08-09 — [blu-ray.com] Heat (1995)" in w.summary                 # its own first 4K, not the set's
    assert w.ids("3") == ["ttH", "ttJ"]                                          # newest first


def test_uk_series_and_final_season_are_tv(w):
    w.calendar = [("Midsomer Murders: Series 25", "2025", "2026-12-02"),
                  ("Tom Clancy's Jack Ryan: The Final Season 4K", "2023", "2026-12-03")]
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Midsomer Murders": show("ttMM", year=1997, votes=900),
                 "Tom Clancy's Jack Ryan": show("ttJR", year=2018)}
    w.run()
    assert "ttJR" in w.ids("1") and "ttMM" in w.ids("2")      # the shows themselves, despite the wording
    import scrape_to_mdblist as s
    assert s.clean("The Final Season (2007)") == ("The Final Season", 2007, False)   # the film keeps its name


def test_joblo_titles_must_be_english_and_have_300_votes(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "The Crippled Masters"), (d(3), "Aces Go Places (4K)"),
                          (d(4), "New Small Film (4K)")]
    w.fixes["manual_adds"] = [{"date": "2026-12-05", "title": "My Own Pick"}]
    w.tmdb_db = {"Alien": movie("tt1"), "The Crippled Masters": movie("ttCM", votes=34),
                 "Aces Go Places": movie("ttAG", votes=5000, lang="cn"), "New Small Film": movie("ttNS", votes=306),
                 "My Own Pick": movie("ttMine", votes=3)}
    w.run()
    assert set(w.ids("1")) == {"tt1", "ttNS", "ttMine"}      # obscure and non-English left out; your manual add kept
    assert "JoBlo title not popular" in w.summary and "JoBlo title not English" in w.summary


def test_manual_add_of_a_re_release_stays_when_joblo_lists_it_too(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("The Gentlemen 4K", "2019", "2020-04-21"), ("Heat 4K", "1995", "2019-05-14")]
    w.joblo["2026-12"] = [(d(2), "The Gentlemen 4K"), (d(1), "Heat (4K) (Steelbook)"), (d(1), "Alien (4K)")]
    w.fixes["manual_adds"] = [{"date": "2026-12-02", "title": "The Gentlemen (2019)"}]
    w.tmdb_db = {"The Gentlemen": movie("ttG", year=2019), "Heat": movie("ttH", year=1995), "Alien": movie("ttA", year=1979)}
    w.run()
    assert w.ids("1") == ["ttG", "ttA"]              # your add is kept once, at its date; the other re-release is not
    assert "ttG" not in w.ids("3") and "ttH" in w.ids("3")


def test_summary_never_says_a_kept_blu_ray_is_leaving():
    import scrape_to_mdblist as s
    want = [{"date": "2026-01-06", "title": "Old Disc"}]
    args = (want, dt.date(2026, 12, 28), dt.date(2026, 1, 1), dt.date(2027, 1, 3))
    assert "Old Disc" in "\n".join(s.soon_lines("4K", *args))
    assert "Old Disc" not in "\n".join(s.soon_lines("Blu-ray (no 4K)", *args))


def test_every_source_empty_leaves_lists_alone(w):
    w.lists["1"] = [("movie", "ttKEEP")]
    w.run()
    assert "Found 0 releases" in w.exit and w.ids("1") == ["ttKEEP"]


def test_joblo_every_month_is_tried_and_refused_months_once_more_later(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.joblo["2026-06"] = [(dt.date(2026, 6, 9), "Heat (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Heat": movie("tt2"), "Ran": movie("tt3")}
    asked = []

    def flaky(y, u):                       # Dec and Jun read; March only on the second try; the rest refused
        m = u.split("new-movies/")[1][:7].replace("/", "-")
        asked.append(m)
        if m == "2026-03" and asked.count(m) == 2:
            return [(dt.date(2026, 3, 3), "Ran (4K)")]
        return w.joblo.get(m, [])
    w.run_hook = lambda s: w.mp.setattr(s, "scrape_month", flaky)
    w.run()
    assert len(set(asked)) == 12                           # never gives up early
    assert asked.count("2026-12") == 1 and asked.count("2026-06") == 1   # a month that was read: asked once
    assert all(asked.count(m) == 2 for m in set(asked) - {"2026-12", "2026-06"})   # refused: one more try, no more
    assert w.ids("1") == ["tt1", "tt2", "tt3"]             # March came through on its second try


def test_scrape_month_reader_retries_once_after_security_check(w):
    import scrape_to_mdblist as s
    page = "## Dec 1\n## [Alien (4K)](https://joblo.com/a)\n"
    for replies, want in (([(403, ""), (200, "Security check"), (200, page)], 1),
                          ([(403, ""), (200, "Security check"), (200, "Security check")], 0)):
        got, it = [], iter(replies)
        w.mp.setattr(s, "fetch", lambda u, h=None, timeout=60: got.append(u) or next(it))
        w.mp.setattr(s.time, "sleep", lambda *_: None)
        assert len(s.scrape_month(2026, "https://www.joblo.com/new-movies/2026/12/4k-blu-ray/date/")) == want
        assert len(got) == 3                                   # direct once, reader twice, nothing else


def test_joblo_refusing_keeps_cached_titles(w):
    w.joblo["2026-12"] = [(d(1 + i % 4), f"Film {i} (4K)") for i in range(30)]
    w.tmdb_db = {f"Film {i}": movie(f"tt{i:03d}") for i in range(30)}
    w.run()
    assert len(w.ids("1")) == 30
    w.joblo = {}
    asked = []
    w.run_hook = lambda s: w.mp.setattr(s, "scrape_month", lambda y, u: asked.append(u) or [])
    w.run(FULL_READ="1")                  # the weekly full read
    assert len(set(asked)) == 12 and len(asked) == 24      # every month tried, refused ones once more
    assert len(w.ids("1")) == 30          # December's titles kept from the last run


def test_sudden_big_drop_is_held_back(w):
    w.joblo["2026-12"] = [(d(1 + i % 4), f"Film {i} (4K)") for i in range(30)]
    w.tmdb_db = {f"Film {i}": movie(f"tt{i:03d}") for i in range(30)}
    w.run()
    c = w.cache
    for k in [k for k in c if k.startswith("Film")]:
        del c[k]                          # pretend nothing was saved, so only 5 titles come through
    (w.tmp / "cache.json").write_text(json.dumps(c))
    w.joblo["2026-12"] = w.joblo["2026-12"][:5]
    w.run()
    assert len(w.ids("1")) == 30 and "would drop from 30 to 5" in w.summary


def test_box_set_from_fixes_adds_every_film(w):
    w.joblo["2026-12"] = [(d(2), "Trilogy Box (4K)")]
    w.fixes["fixes"] = {"Trilogy Box (4K)": {"films": [{"search": "A", "year": 2001}, {"search": "B", "year": 2002}]}}
    w.tmdb_db = {"A": movie("ttA", year=2001), "B": movie("ttB", year=2002)}
    w.run()
    assert set(w.ids("1")) == {"ttA", "ttB"}


def test_backup_source_box_set_adds_its_popular_films_newest_4k_first(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.calendar = [("Kung Fu Panda 3-Movie Collection 4K", "", "2026-12-09")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.collections = {"Kung Fu Panda": [("Kung Fu Panda", "2008-06-04", "ttK1", 9000),
                                       ("Kung Fu Panda 2", "2011-05-25", "ttK2", 6000),
                                       ("Kung Fu Panda 3", "2016-01-23", "ttK3", 300)]}   # 3 isn't popular
    w.run()
    assert w.ids("1") == ["ttK1", "ttK2", "tt1"]   # set films (same day: most popular first, owner 15 Dec), then Alien


def test_box_set_names_and_film_counts_pick_the_right_collection(w):
    w.calendar = [("Star Trek: The Original Motion Picture 6-Movie Collection 4K", "", "2026-12-09"),
                  ("Avatar: Ultimate 3-Movie Collection 4K", "", "2026-12-08")]
    w.collections = {"Star Trek Kelvin": [(f"Kelvin {i}", f"20{i}0-01-01", f"ttKV{i}", 9000) for i in (0, 1)],
                     "Star Trek Original": [(f"Trek {i}", f"198{i}-01-01", f"ttST{i}", 9000) for i in range(6)],
                     "Avatar": [("Avatar", "2009-12-18", "ttA1", 9000), ("Avatar 2", "2022-12-16", "ttA2", 9000),
                                ("Avatar 3", "2025-12-19", "ttA3", 9000), ("Avatar 4", "2029-12-21", "ttA4", 9000)]}
    w.run()
    ids = w.ids("1")
    assert ids[:6] == [f"ttST{i}" for i in (5, 4, 3, 2, 1, 0)]   # the 6-film collection, not the 2-film one
    assert ids[6:] == ["ttA3", "ttA2", "ttA1"]                     # "Ultimate" ignored; unreleased Avatar 4 left out


def test_titles_joined_by_slash_are_a_box_set(w):
    w.calendar = [("Gremlins / Gremlins 2: The New Batch 4K", "1984", "2026-12-09")]
    w.pmn = """<h3>Dec 08, 2026</h3><ul><li>Bloodsport / Kickboxer (1988) – Studio</li></ul>"""
    w.tmdb_db = {"Gremlins": movie("ttG1", year=1984), "Gremlins 2: The New Batch": movie("ttG2", year=1990),
                 "Bloodsport": movie("ttBS", year=1988), "Kickboxer": movie("ttKB", year=1989)}
    w.run(today="2026-12-07")
    assert set(w.ids("1")) == {"ttG1", "ttG2"}          # 4K: both films, not just Gremlins 2
    assert w.ids("2") == []                               # regular Blu-ray box sets are never added


def test_a_known_year_is_never_ignored_by_decades(w):
    w.strict_years = True
    w.pmn = """<h3>Dec 08, 2026</h3><ul><li>Frankenstein (1981) – Studio</li>
<li>Heat (1996) – Studio</li></ul>"""
    w.tmdb_db = {"Frankenstein": {**movie("ttYF", year=1974, votes=90000), "rerelease": 1981},
                 "Heat": movie("ttHE", year=1995, votes=90000)}
    w.run(today="2026-12-07")
    assert w.ids("2") == ["ttHE"]       # Heat (1995) is a year off: fine. 1974 for a 1981 film: no match,
                                        # even though TMDB's year search finds it through a 1981 re-release


def test_dash_titles_and_tv_season_years_match_the_right_thing(w):
    w.strict_years = True
    w.calendar = [("Mission: Impossible - Fallout 4K", "2018", "2026-12-09"),
                  ("Fallout: Season Two 4K", "2025", "2026-12-08")]
    w.tmdb_db = {"Mission: Impossible - Fallout": movie("ttMIF", year=2018),
                 "Mission: Impossible": show("ttMI66", year=1966), "Fallout": show("ttFO", year=2024)}
    asked = []
    w.run_hook = lambda s: w.mp.setattr(s, "tmdb", lambda p, **k: asked.append((p, k)) or w._tmdb(p, **k))
    w.run()
    assert set(w.ids("1")) == {"ttMIF", "ttFO"}       # the film itself, not the 1966 TV show
    assert not any(p == "search/tv" and "first_air_date_year" in k for p, k in asked)   # a season's year is not the show's


def test_parallel_tmdb_lookups_give_exactly_the_same_lists(tmp_path, monkeypatch):
    def setup(world):
        world.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Memoris of a Geisha (4K)"), (d(3), "Heat (4K)")]
        world.calendar = [("Kung Fu Panda 2-Movie Collection 4K", "", "2026-12-09"),
                          ("Heat 4K", "", "2026-12-03"), ("Obscure Thing 4K", "", "2026-12-02")]
        world.tmdb_db = {"Alien": movie("tt1"), "Heat": movie("tt2"), "Obscure Thing": {**movie("tt9"), "vote_count": 5},
                         "of a Geisha": {**movie("ttG"), "title": "Memoirs of a Geisha"}}
        world.collections = {"Kung Fu Panda": [("Kung Fu Panda", "2008-06-04", "ttK1", 9000),
                                               ("Kung Fu Panda 2", "2011-05-25", "ttK2", 6000)]}
        return world
    results = []
    for n, workers in ((1, "1"), (2, "8")):
        (tmp_path / str(n)).mkdir()
        world = setup(World(tmp_path / str(n), monkeypatch))
        world.run(TMDB_WORKERS=workers)
        results.append((world.ids("1"), world.ids("2"), world.summary))
    assert results[0] == results[1]
    assert results[0][0][:2] == ["ttK1", "ttK2"]


def test_complete_collection_of_a_tv_show_is_the_show(w):
    w.calendar = [("Game of Thrones: The Complete Collection 4K", "", "2026-12-09"),
                  ("Obscure Show: The Complete Collection 4K", "", "2026-12-08")]
    w.tmdb_db = {"Game of Thrones": show("ttGOT"), "Obscure Show": show("ttOBS", votes=20)}
    w.run()
    assert w.ids("1") == ["ttGOT"]                  # added as the show; the unpopular one isn't
    assert "TMDB lookup failed" not in w.summary


def test_4k_votes_300_for_new_films_600_for_older_from_every_source(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Small New (4K)"), (d(3), "Small Old (4K)")]
    w.calendar = [("Mid New 4K", "2025", "2026-12-03"), ("Mid Old 4K", "1990", "2026-11-17"),
                  ("Known Old 4K", "1988", "2026-11-12"), ("Foreign Film 4K", "", "2026-11-10"),
                  ("Tiny Film 4K", "", "2026-11-03")]
    w.tmdb_db = {"Alien": movie("tt1", year=1979), "Small New": movie("ttSN", votes=320, year=2026),
                 "Small Old": movie("ttSO", votes=320, year=1985), "Mid New": movie("ttMN", votes=500, year=2025),
                 "Mid Old": movie("ttMO", votes=500, year=1990), "Known Old": movie("ttKO", votes=750, year=1988),
                 "Foreign Film": movie("ttF", votes=50000, lang="ko"), "Tiny Film": movie("ttT", votes=40)}
    w.run()
    assert set(w.ids("1")) == {"tt1", "ttSN", "ttMN", "ttKO"}   # new: 300+; older: 600+; JoBlo and backups alike
    assert "not English" in w.summary

def test_new_film_does_not_drop_out_on_new_years_day(w):
    w.calendar = [("Late Film 4K", "2025", "2026-12-15"), ("Old Film 4K", "2020", "2026-12-14")]
    w.tmdb_db = {"Late Film": movie("ttLF", votes=400, year=2025), "Old Film": movie("ttOL", votes=400, year=2020)}
    w.run(today="2026-12-20")
    assert w.ids("1") == ["ttLF"]                       # a 2025 film out on 4K in 2026: new, 300+ is enough
    w.run(today="2027-01-03")
    assert w.ids("1") == ["ttLF"]                       # still new on 3 January: judged by its release, not today


def test_title_left_out_for_votes_comes_back_as_soon_as_the_bar_is_lowered(w):
    w.calendar = [("Cult Film 4K", "1983", "2026-11-17")]
    w.tmdb_db = {"Cult Film": movie("ttCF", votes=650, year=1983)}
    w.run(VOTE_GRACE="300")                             # bar 700: left out
    assert "ttCF" not in w.ids("1")
    w.run(VOTE_GRACE="400")                             # bar 600 the next day: in, without waiting 9 days
    assert "ttCF" in w.ids("1")


def test_regular_bluray_movies_300_votes_if_new_3000_if_older_never_if_4k(w):
    w.pmn = """<h3>Dec 08, 2026</h3><ul>
<li>Buddy (2026) – Well Go USA</li>
<li>Tiny Film (2026) – Nobody</li>
<li>Has Both (2026) – Studio</li><li>Has Both 4K (2026) – Studio</li>
<li>Old Film (1999) – Studio</li><li>Obscure Old (1999) – Studio</li><li>Little Old (1999) – Studio</li></ul>"""
    w.tmdb_db = {"Buddy": movie("ttBUD", votes=341, year=2026), "Tiny Film": movie("ttTF", votes=40, year=2026),
                 "Has Both": movie("ttHB", votes=5000, year=2026), "Old Film": movie("ttOF", votes=90000, year=1999),
                 "Obscure Old": movie("ttOO", votes=750, year=1999), "Little Old": movie("ttLO", votes=550, year=1999)}
    w.run(today="2026-12-07")
    assert w.ids("2") == ["ttOF", "ttOO", "ttBUD"]  # new film: 341 votes is enough; old: 600+ (1000 less the grace); never 4K titles
    assert "ttHB" in w.ids("1") and "ttHB" not in w.ids("2")    # it has a 4K release: 4K list only


def test_bluray_list_never_takes_a_title_any_source_ever_listed_on_4k(w):
    w.calendar = [("Casablanca 4K", "1942", "2019-05-14"),                 # a 4K disc from years ago
                  ("Casablanca", "1942", "2026-12-04"), ("Heat", "1995", "2026-12-04"),
                  ("Euphoria: Season Three", "2026", "2026-12-09"), ("Euphoria: Season One 4K", "2019", "2023-03-07")]
    w.tmdb_db = {"Casablanca": movie("ttC", year=1942), "Heat": movie("ttH", year=1995),
                 "Euphoria": show("ttE", votes=10000)}
    w.run()
    assert w.ids("2") == ["ttH"]                  # Casablanca and Euphoria have 4K; Heat doesn't
    assert "already has a 4K release" in w.summary
    asked = []
    w.run_hook = lambda s: w.mp.setattr(s, "fetch", lambda u, h=None, timeout=60: asked.append(u) or w._fetch(u, h, timeout))
    w.calendar.append(("Heat 4K", "1995", "2026-12-10"))                  # now Heat gets a 4K release too
    w.run()
    assert w.ids("2") == [] and "ttH" in w.ids("1")
    assert "Heat (1995) — *moved to the 4K list*" in w.summary
    assert not any("year=2019&month=5" in u for u in asked)              # a past month is read only once


def test_all_time_list_adds_older_4k_from_bluray_com_and_never_removes(w):
    w.have = {"1", "2", "3"}
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.calendar = [("Heat 4K", "1995", "2019-05-14"), ("Ran 4K", "1985", "2018-03-06"),
                  ("Obscure Thing 4K", "2001", "2017-02-07"), ("Foreign Hit 4K", "2010", "2020-01-14")]
    w.tmdb_db = {"Alien": movie("tt1"), "Heat": movie("tt2", year=1995), "Ran": movie("tt3", year=1985),
                 "Obscure Thing": movie("tt9", votes=50, year=2001), "Foreign Hit": movie("ttF", lang="fr", year=2010)}
    w.run()
    assert w.ids("1") == ["tt1"]                       # the 12-month list is unchanged
    assert w.ids("3") == ["tt2", "tt3"]                # older 4K only (popular, English, newest first): not Alien yet
    w.run()
    assert w.calls == 0                                # nothing new: no MDBList calls
    w.joblo["2027-12"] = [(d(1, 12, 2027), "Base (4K)")]
    w.tmdb_db["Base"] = movie("ttB", year=2027)
    w.run(today="2027-12-20")                          # a year on: Alien left the 12-month window...
    assert w.ids("1") == ["ttB"]
    assert set(w.ids("3")) == {"tt1", "tt2", "tt3"}    # ...so it moved into the all-time list


def test_site_down_keeps_its_titles_at_their_own_dates_never_today(w):
    w.calendar = [("Small Film 4K", "1990", "2026-03-10")]
    w.tmdb_db = {"Small Film": movie("ttSF", votes=650, year=1990), "Base": movie("ttB")}
    w.joblo["2026-12"] = [(d(1), "Base (4K)")]
    w.run(VOTE_GRACE="300")                            # 650 votes, bar 700: left out
    assert w.ids("1") == ["ttB"]
    w.calendar = []                                    # blu-ray.com down the next day, and the bar is now 600
    w.run(today="2026-12-10", VOTE_GRACE="400")
    assert "ttSF" in w.ids("1")
    assert "2026-03-10 — [blu-ray.com] Small Film (1990)" in w.summary   # at its real date, not "today"


def test_only_titles_still_in_the_4k_list_when_they_age_out_move_to_all_time(w):
    w.have = {"1", "2", "3"}
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Wrong Match (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Wrong Match": movie("ttW")}
    w.run()
    assert set(w.ids("1")) == {"tt1", "ttW"} and w.ids("3") == []        # no overlap while they're recent
    w.fixes["fixes"]["Wrong Match (4K)"] = {"skip": True}                 # fixed: it's not a real 4K release
    w.run(today="2026-12-10")
    w.joblo = {"2027-12": [(d(1, 12, 2027), "Heat (4K)")]}
    w.tmdb_db["Heat"] = movie("tt2")
    w.run(today="2027-12-20")                                             # a year on, both are past the window
    assert w.ids("3") == ["tt1"]                                          # only Alien moves in


def test_all_time_list_new_titles_go_to_the_bottom_then_monthly_rebuild_puts_newest_first(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Heat 4K", "1995", "2019-05-14"), ("Ran 4K", "1985", "2018-03-06"),
                  ("Faded 4K", "1990", "2017-01-10")]
    w.tmdb_db = {"Heat": movie("tt2", year=1995), "Ran": movie("tt3", year=1985), "Faded": movie("ttX", year=1990),
                 "Alien": movie("tt1", year=1979), "Shows Up": show("ttS"), "Base": movie("ttB")}
    w.joblo["2026-12"] = [(d(1), "Base (4K)")]
    w.run()
    assert w.ids("3") == ["tt2", "tt3", "ttX"]                            # first fill: newest first (Base is in the 4K list)
    w.calendar += [("Alien 4K", "1979", "2025-12-10"), ("Shows Up: The Complete Series 4K", "2019", "2025-12-09")]
    w.tmdb_db["Faded"]["votes"] = 50                                      # Faded no longer qualifies
    w.run(today="2026-12-12")                                             # blu-ray.com history now knows two more
    assert w.ids("3") == ["tt2", "tt3", "ttX", "tt1", "ttS"]              # same month: new ones added at the bottom
    w.run(today="2027-01-02")                                             # a new month: rebuilt in order
    assert w.ids("3") == ["tt1", "ttS", "tt2", "tt3", "ttX"]              # newest 4K first; Faded kept in its place
    assert "All-time" in w.summary and "Added (" not in w.summary.split("All-time")[-1]   # re-adding isn't "new"
    w.run(today="2027-01-03")
    assert w.calls == 0                                                   # rebuilt once a month only


def test_all_time_list_with_no_saved_memory_is_replaced_in_order(w):
    w.have = {"1", "2", "3"}
    w.lists["3"] = [("movie", "ttOld"), ("movie", "ttB"), ("movie", "tt3")]   # left from before cache.json was reset
    w.calendar = [("Heat 4K", "1995", "2019-05-14"), ("Ran 4K", "1985", "2018-03-06")]
    w.tmdb_db = {"Heat": movie("tt2", year=1995), "Ran": movie("tt3", year=1985), "Base": movie("ttB")}
    w.joblo["2026-12"] = [(d(1), "Base (4K)")]
    w.run()
    assert w.ids("3") == ["tt2", "tt3"]       # stray titles gone (ttB is in Latest 4K), newest first


def test_all_time_rebuild_drops_a_title_now_in_the_latest_4k_list(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Heat 4K", "1995", "2019-05-14"), ("Some Show: Season 1 4K", "2019", "2020-03-03")]
    w.tmdb_db = {"Heat": movie("tt2", year=1995), "Some Show": show("ttS"), "Base": movie("ttB")}
    w.joblo["2026-12"] = [(d(1), "Base (4K)")]
    w.run()
    assert w.ids("3") == ["ttS", "tt2"]
    w.joblo["2026-12"].append((d(2), "Some Show: Season 2 (4K)"))     # a new season: the show is in Latest 4K now
    w.run(today="2027-01-02")                                         # the monthly rebuild
    assert "ttS" in w.ids("1") and w.ids("3") == ["tt2"]              # never in both lists


def test_a_long_list_read_a_page_at_a_time_is_read_in_full(w):
    w.have = {"1", "2", "3"}
    w.calendar = [(f"Film {i} 4K", "2000", f"2018-{i:02d}-01") for i in range(1, 13)]
    w.tmdb_db = {f"Film {i}": movie(f"tt{i:02d}", year=2000) for i in range(1, 13)}
    w.tmdb_db["Base"] = movie("ttB")
    w.joblo["2026-12"] = [(d(1), "Base (4K)")]
    w.lists["3"] = [("movie", "ttOld")] + [("movie", f"tt{i:02d}") for i in range(1, 13)]   # 13 titles, stray first
    w.page = 5
    w.run()
    assert w.ids("3") == [f"tt{i:02d}" for i in range(12, 0, -1)]      # every page read: stray one gone, in order


def test_all_time_monthly_rebuild_survives_running_out_of_calls(w):
    w.have = {"1", "2", "3"}
    w.calendar = [(f"Film {i} 4K", "2000", f"2018-{i:02d}-01") for i in range(1, 13)]
    w.tmdb_db = {f"Film {i}": movie(f"tt{i:02d}", year=2000) for i in range(1, 13)}
    w.tmdb_db["Base"] = movie("ttB")
    w.joblo["2026-12"] = [(d(1), "Base (4K)")]
    w.run()
    w.mp.setenv("ADD_BATCH", "5")
    w.calendar.append(("Newest 4K", "2000", "2025-06-03"))
    w.tmdb_db["Newest"] = movie("ttN", year=2000)
    w.limit = 4                                                           # runs out part way through the rebuild
    w.run(today="2027-01-02")
    assert len(w.ids("3")) < 13                                           # really did stop part way
    w.limit = 10 ** 9
    w.run(today="2027-01-03")
    assert w.ids("3") == ["ttN"] + [f"tt{i:02d}" for i in range(12, 0, -1)]   # finished next day, in order


def test_all_time_list_older_box_sets_use_tmdb_only_never_set_pages(w):
    w.calendar = [("Obscure Films 5-Movie Collection 4K", "", "2019-05-14"),   # an old set TMDB doesn't know
                  ("Heat", "1995", "2026-12-04")]
    w.tmdb_db = {"Heat": movie("ttH", year=1995)}
    asked = []
    w.run_hook = lambda s: w.mp.setattr(s, "fetch", lambda u, h=None, timeout=60: asked.append(u) or w._fetch(u, h, timeout))
    w.run()
    assert not any("quicksearch" in u for u in asked)        # no slow blu-ray.com set-page reads for old sets
    assert "ttH" in w.ids("2")


def test_all_time_list_missing_is_only_looked_for_weekly(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.run()
    assert "create a static list named 'All 4K Blu-ray Releases (2016-)'" in w.summary
    w.run()
    assert w.calls == 0


def test_typo_fix_never_swaps_in_a_different_word(w):
    w.joblo["2026-12"] = [(d(2), "Consenting Adultery (2006)"), (d(3), "Raider on the Rain (4K)")]
    w.tmdb_db = {"Adultery": {**movie("ttCA", year=2007), "title": "Consenting Adults"},
                 "Consenting": {**movie("ttCA", year=2007), "title": "Consenting Adults"},
                 "Raider the Rain": {**movie("ttRR", year=1970), "title": "Rider on the Rain"},
                 "on the Rain": {**movie("ttRR", year=1970), "title": "Rider on the Rain"}}
    w.run()
    assert "ttCA" not in w.ids("1")       # 'Adultery' is a different word, not a slip of 'Adults'
    assert "ttRR" in w.ids("1")           # 'Raider' -> 'Rider' is a slip


def test_3d_edition_is_found_but_a_3d_title_keeps_its_name(w):
    w.calendar = [("The LEGO Movie 3D", "2014", "2026-11-10"), ("Step Up 3D 4K", "2010", "2026-11-12")]
    w.tmdb_db = {"The LEGO Movie": movie("ttLM", year=2014), "Step Up 3D": movie("ttSU3", year=2010),
                 "Step Up": movie("ttSU1", year=2006)}
    w.run()
    assert "ttSU3" in w.ids("1") and "ttSU1" not in w.ids("1")     # 'Step Up 3D' is the film's real name
    assert w.ids("2") == ["ttLM"]                                    # 'The LEGO Movie 3D' is The LEGO Movie


def test_anthology_is_a_box_set(w):
    w.joblo["2026-12"] = [(d(2), "Mad Max Anthology (4K)")]
    w.collections = {"Mad Max": [("Mad Max", "1979-04-12", "ttM1", 5000), ("Mad Max 2", "1981-12-24", "ttM2", 5000)]}
    w.run()
    assert set(w.ids("1")) == {"ttM1", "ttM2"}


def test_typo_is_fixed_but_sequel_numbers_must_match(w):
    w.joblo["2026-12"] = [(d(2), "Memoris of a Geisha (4K)"), (d(3), "Toy Stroy 3 (4K)")]
    w.tmdb_db = {"of a Geisha": {**movie("ttG"), "title": "Memoirs of a Geisha"},
                 "Toy 3": {**movie("ttT2"), "title": "Toy Story 2"},
                 "Stroy 3": {**movie("ttT2"), "title": "Toy Story 2"}}
    w.run()
    assert "ttG" in w.ids("1")            # Memoris -> Memoirs
    assert "ttT2" not in w.ids("1")       # a Toy Story 3 typo never becomes Toy Story 2
    assert "Typo fixed automatically" in w.summary


def test_weekly_check_rebuilds_a_list_emptied_by_hand(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.run()
    w.lists["1"] = []
    w.run(today="2026-12-06")
    assert w.ids("1") == []               # within a week: not checked, costs nothing
    w.run(today="2026-12-13")
    assert w.ids("1") == ["tt1"]


def test_a_title_mdblist_doesnt_know_is_left_out_instead_of_rebuilding_every_run(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Brazil (4K)"), (d(3), "Casino (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Brazil": movie("tt2"), "Casino": movie("tt3")}
    w.mdb_unknown = {"tt2"}
    w.run()
    assert w.ids("1") == ["tt3", "tt1"]
    w.adds = 0
    w.run(today="2026-12-13")                       # the weekly check finds Brazil missing: no rebuild for it
    assert w.adds == 0 and w.ids("1") == ["tt3", "tt1"]
    assert "movie:tt2" in json.loads((w.tmp / "cache.json").read_text())["__mdb_missing__"]
    w.adds = 0
    w.run(today="2026-12-14")                       # looked up again: still unknown, so still no rebuild
    assert w.adds == 0 and w.ids("1") == ["tt3", "tt1"]
    w.mdb_unknown, w.mdb_titles = set(), {"tt2": "Brazil"}
    w.run(today="2026-12-14")                       # the next run: MDBList knows it now, so it goes in
    assert w.ids("1") == ["tt3", "tt2", "tt1"]


def test_a_show_mdblist_knows_only_by_tmdb_id_goes_in_that_way(w):
    w.have.add("4")
    w.tv = {"32": {"name": "Garfield Like", "seasons": [(1, "2026-12-07")]}}
    w.mdb_unknown, w.mdb_tmdb_known = {"tt932"}, {"32"}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.ids("4") == []                          # MDBList has no IMDb id for it
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.ids("4") == ["tmdb:32"]                  # the next run: sent by its TMDB id
    w.adds = 0
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.adds == 0 and w.ids("4") == ["tmdb:32"]  # and then left alone
    w.tv["32"]["imdb"] = "tt9320"                     # TMDB gives it a new IMDb id MDBList doesn't know either
    w.mdb_unknown.add("tt9320")
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.ids("4") == ["tmdb:32"]                  # still in, by its TMDB id


def test_a_show_that_gets_new_ids_on_tmdb_stays_in_the_list(w):
    w.have.add("4")
    w.tv = {"33": {"name": "Garfield Two", "seasons": [(1, "2026-12-07")]}}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.ids("4") == ["tt933"]
    w.tv = {"34": {"name": "Garfield Two", "seasons": [(1, "2026-12-07")], "imdb": "tt9340"}}   # new TMDB and IMDb ids
    w.adds = 0
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.adds == 0 and w.ids("4") == ["tt933"]   # kept as it was: not removed, not re-added
    assert "no longer qualifies" not in w.summary
    w.tv = {"35": {"name": "Garfield Two", "seasons": [(1, "2026-12-07")], "imdb": "tt9340"}}   # TMDB id only
    w.run(today="2026-12-10", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.adds == 0 and w.ids("4") == ["tt933"]


def test_a_title_added_later_goes_above_its_day(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(3), "Brazil (4K)"), (d(3), "Casino (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Brazil": movie("tt2"), "Casino": movie("tt3"), "Dune": movie("tt4")}
    w.run()
    assert w.ids("1") == ["tt2", "tt3", "tt1"]
    w.joblo["2026-12"].append((d(3), "Dune (4K)"))             # same day, found a run later
    w.run()
    assert w.ids("1") == ["tt4", "tt2", "tt3", "tt1"]          # owner, 12 Dec: above the ones already in


def test_vod_a_film_whose_home_date_moves_later_stays_in(w):
    w.have.add("4")
    w.vod = {"tt1096": vod("Digger Like", "2026-12-05", votes=50000, cinema=True)}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1096"]
    w.vod["tt1096"] = vod("Digger Like", "2026-12-29", votes=50000, cinema=True)   # a source moves it later
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1096"]                   # owner, 12 Dec: it was out already, so it stays


def test_vod_a_cinema_film_with_a_home_date_long_after_cinemas_stays_out(w):
    w.have.add("4")
    w.vod = {"tt1097": vod("Audrey Like", "2026-12-07", votes=5000, year=2025, cinema=False, limited="2025-03-28"),
             "tt1098": vod("Normal Cinema Film", "2026-12-07", votes=5000)}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1098"]                   # owner, 12 Dec: it was out at home long before
    assert "already out at home before, most likely" in w.summary


def test_titles_out_the_same_day_go_most_popular_first(w):
    w.have.add("4")
    w.vod = {"tt1201": vod("Small Film", "2026-12-07", votes=1200), "tt1202": vod("Big Film", "2026-12-07", votes=90000),
             "tt1203": vod("Middle Film", "2026-12-07", votes=8000)}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1202", "tt1203", "tt1201"]     # owner, 15 Dec: most popular first within a day


def test_only_removals_take_titles_off_without_a_rebuild(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Brazil (4K)"), (d(3), "Casino (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Brazil": movie("tt2"), "Casino": movie("tt3")}
    w.run()
    w.adds = 0
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(3), "Casino (4K)")]
    w.run()
    assert w.ids("1") == ["tt3", "tt1"] and w.adds == 0      # Brazil removed, nothing taken off and re-added


# ---------------------------------------------------------------- regular Blu-ray list
def test_a_film_on_disc_counts_imdb_votes_when_tmdb_is_short(w):
    w.joblo["2026-12"] = [(d(1), "Sense and Sensibility (4K)"), (d(2), "Detroit Rock City (4K)"),
                          (d(3), "Small Film (4K)"), (d(4), "Old Small Film (4K)")]
    w.tmdb_db = {"Sense and Sensibility": movie("ttSS", votes=200, year=2026),     # new: IMDb 15,000: in
                 "Detroit Rock City": movie("ttDRC", votes=486, year=1999),        # older: IMDb 42,000: in
                 "Small Film": movie("ttSF", votes=150, year=2026),                # new: IMDb 2,000: out
                 "Old Small Film": movie("ttOSF", votes=300, year=1990)}           # older: IMDb 15,000: out
    w.imdb = {"ttSS": 15000, "ttDRC": 42000, "ttSF": 2000, "ttOSF": 15000}
    w.run()
    assert w.ids("1") == ["ttDRC", "ttSS"]
    w.imdb["ttSF"] = 9000                 # a disc the list is missing goes in when it gets there, at its own date
    w.run()
    assert w.ids("1") == ["ttSF", "ttDRC", "ttSS"]


def test_a_major_studio_s_day_one_disc_needs_no_votes(w):
    w.joblo["2026-12"] = [(d(14), "Batman: Knightfall Part 2 (4K)"), (d(14), "Cheap Thriller (4K)"),
                          (d(14), "Old Studio Film (4K)")]
    w.tmdb_db = {"Batman: Knightfall Part 2": movie("ttBK", votes=0, year=2026),
                 "Cheap Thriller": movie("ttCT", votes=0, year=2026),
                 "Old Studio Film": movie("ttOS", votes=10, year=2026)}
    w.vod = {"ttBK": vod("Batman: Knightfall Part 2", "2026-12-15", votes=0, cinema=False,
                         makers=["Warner Bros. Animation"]),                  # disc 14 Dec, digital 15 Dec: day one
             "ttCT": vod("Cheap Thriller", "2026-12-15", votes=0, cinema=False, makers=["Tiny Films"]),
             "ttOS": vod("Old Studio Film", "2026-06-01", votes=0, cinema=False,
                         makers=["Warner Bros. Pictures"])}                   # out since June: needs its votes
    w.run(today="2026-12-13", LOOKAHEAD_DAYS="2")
    assert w.ids("1") == ["ttBK"]


def test_bluray_list_only_popular_titles_without_4k(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.calendar = [("Euphoria: Season Three", "2026", "2026-12-09"), ("Small Show: Season One", "2026", "2026-12-09"),
                  ("Sinners", "2025", "2026-12-02"), ("Casablanca", "1942", "2026-12-04"),
                  ("Alien", "1979", "2026-12-01"), ("Big Hit", "2026", "2026-12-03")]
    w.tmdb_db = {"Alien": movie("tt1", year=1979), "Euphoria": show("ttE", votes=10000),
                 "Small Show": show("ttS", votes=500), "Sinners": movie("ttSin", votes=6000),
                 "Casablanca": movie("ttC", year=1942), "Big Hit": movie("ttBig", year=2026),
                 "_has4k_ttBig": True}
    w.run()
    assert w.ids("1") == ["tt1"]
    assert w.ids("2") == ["ttE", "ttC", "ttSin"]   # old Casablanca too (popular, no 4K); Alien has 4K


def test_missing_optional_lists_dont_break_the_4k_list(w):
    w.have = {"1"}
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.calendar = [("Euphoria: Season Three", "2026", "2026-12-09")]
    w.tmdb_db = {"Alien": movie("tt1"), "Euphoria": show("ttE")}
    w.run()
    assert w.exit is None and w.ids("1") == ["tt1"]
    assert "create a static list" in w.summary


# ---------------------------------------------------------------- fixes.json
def test_broken_fixes_file_uses_last_good_copy(w):
    w.joblo["2026-12"] = [(d(2), "Typo Titel (4K)")]
    w.fixes["fixes"] = {"Typo Titel (4K)": {"type": "movie", "search": "Typo Title"}}
    w.tmdb_db = {"Typo Title": movie("ttFix")}
    w.run()
    assert w.ids("1") == ["ttFix"]
    w.fixes_raw = '{"fixes": {"Typo Titel (4K)": {"type": "movie", "search": "Typo Title"},}}'   # stray comma
    w.run()
    assert w.exit is None and w.ids("1") == ["ttFix"]
    assert "has a mistake" in w.summary


def test_bad_fix_entry_and_manual_add(w):
    w.joblo["2026-12"] = [(d(2), "Alien (4K)")]
    w.fixes = {"fixes": {"Alien (4K)": "oops"}, "manual_adds": [{"date": "2026-12-04", "title": "Heat (1995)"},
                                                              {"title": "No Date"}]}
    w.tmdb_db = {"Alien": movie("tt1"), "Heat": movie("ttHeat", year=1995)}
    w.run()
    assert w.ids("1") == ["ttHeat", "tt1"]
    assert "isn't in a form I understand" in w.summary and "needs a" in w.summary


def test_summary_shows_added_removed_with_reasons_and_full_list(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Heat (4K)"), (d(3), "Ran (4K)")]
    w.joblo["2026-01"] = [(d(2, 1), "Old Film (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Heat": movie("tt2"), "Ran": movie("tt3"), "Old Film": movie("tt4")}
    w.run()
    assert "**Added (4):**" in w.summary                       # the first run lists what it added
    assert "<details><summary>Full 4K list — 4 titles" in w.summary
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Heat (4K)")]     # Ran no longer listed
    w.joblo["2027-01"] = [(d(3, 1, 2027), "Brand New (4K)")]
    w.tmdb_db["Brand New"] = movie("tt5")
    w.fixes = {"fixes": {"Heat (4K)": {"skip": True}}, "manual_adds": []}
    w.run(today="2027-01-04")                                  # January 2026 has left the 12-month window
    assert "**Removed (3):**" in w.summary
    assert "Old Film (4K) — *older than the 12-month window*" in w.summary
    assert "Heat (4K) — *skipped in fixes.json*" in w.summary
    assert "Ran (4K) — *no longer listed by its source*" in w.summary
    assert "2027-01-03 — Brand New (4K)" in w.summary
    assert w.ids("1") == ["tt5", "tt1"]


PMN_PAGE = """<h2>December 2026 4K &amp; Blu-ray Releases</h2><h3>Dec 08, 2026</h3><ul>
<li>Jerry Maguire 4K (30th Anniversary Edition) (1996) &#8211; Sony Pictures</li>
<li>Bullitt (Limited Edition) (1968) – Arrow</li>
<li>The Host 4K (괴물) (2006) – Magnolia Pictures</li>
<li><a href="https://physicalmedia.news/news/x/">The Big Combo (4K Restoration | Standard Edition)</a> (1949) – Ignite Films</li>
<li>Euphoria: The Complete Third Season (2026) – HBO</li>
</ul><h3>Dec 15, 2026</h3><ul><li>Avatar: Fire and Ash 4K (Collector&#8217;s Edition) (2025) – Disney / Buena Vista</li></ul>
<h3>About Physical Media News</h3><ul><li>News</li></ul>"""


def test_one_impossible_date_never_loses_a_whole_site(w):
    w.run()
    s = w.s
    page = "<h3>Sep 31, 2026</h3><li>Bad Day 4K (2001)</li><h3>Dec 08, 2026</h3><li>Heat 4K (1995) – Label</li>"
    assert s.parse_physicalmedia(page) == [(d(8), s.PMN_TAG + "Heat (1995)")]
    assert s.min_votes("X", {"year": "?"}, "2026-12-01") == 600     # an odd year: treated as an older film


def test_physicalmedia_parser_keeps_4k_entries_only(w):
    import scrape_to_mdblist as s
    assert s.parse_physicalmedia(PMN_PAGE) == [
        (d(8), "[physicalmedia] Jerry Maguire (1996)"), (d(8), "[physicalmedia BD] Bullitt (1968)"),
        (d(8), "[physicalmedia] The Host (2006)"), (d(8), "[physicalmedia BD] The Big Combo (1949)"),
        (d(8), "[physicalmedia BD] Euphoria: The Complete Third Season"),
        (d(15), "[physicalmedia] Avatar: Fire and Ash (2025)")]


def test_physicalmedia_is_the_main_backup_and_feeds_the_bluray_list(w):
    w.pmn = PMN_PAGE
    w.calendar = [("Jerry Maguire 4K", "1996", "2026-12-09")]          # blu-ray.com says a day later
    w.tmdb_db = {"Jerry Maguire": movie("ttJ", year=1996), "Avatar: Fire and Ash": movie("ttA"), "Bullitt": movie("ttB", year=1968),
                 "Euphoria": show("ttE", votes=9000)}
    w.run(today="2026-12-07")
    assert w.ids("2") == ["ttB", "ttE"]                    # the show's Blu-ray, and popular old Bullitt (no 4K)
    assert "2026-12-08 — [physicalmedia] Jerry Maguire (1996)" in w.summary   # physicalmedia.news wins


def test_physicalmedia_titles_are_remembered_after_they_leave_its_upcoming_page(w):
    w.pmn = PMN_PAGE
    w.tmdb_db = {"Jerry Maguire": movie("ttJ", year=1996), "The Host": movie("ttH", lang="ko", year=2006),
                 "Avatar: Fire and Ash": movie("ttA")}
    w.run(today="2026-12-09")
    assert w.ids("1") == ["ttA", "ttJ"]          # Korean film left out (English only)
    w.pmn = "<h2>December 2026 4K &amp; Blu-ray Releases</h2>" + PMN_PAGE.split("</ul>", 1)[1]   # Dec 8 gone
    w.run(today="2026-12-11")
    assert "ttJ" in w.ids("1")                   # still listed from what the page showed earlier


# ---------------------------------------------------------------- parsers and dates
def test_parsers(w):
    import scrape_to_mdblist as s
    html = ('<h2>Dec 1</h2><h2><a href="/x">Alien (4K)</a></h2><h2>December 8</h2>'
            '<h2><a href="/z">Jerry Maguire (4K)</a></h2><h2>Popular News</h2><h2><a href="/n">News</a></h2>')
    assert s.parse_html(html, 2026) == [(d(1), "Alien (4K)"), (d(8), "Jerry Maguire (4K)")]
    md = "## Dec 1\n## [Alien (4K)](https://joblo.com/a)\n[Next](https://x)\n## Popular News\n[N](https://joblo.com/n)\n"
    assert s.parse_markdown(md, 2026) == [(d(1), "Alien (4K)")]
    assert s.clean("The Sopranos: The Complete Series 4K") == ("The Sopranos", None, True)
    assert s.clean("The Evil Dead (1981) 45th Anniversary (4K)") == ("The Evil Dead", 1981, False)
    assert s.clean("Campfire Cooking in Another World: The Complete Season (2025)") == ("Campfire Cooking in Another World", 2025, True)
    assert s.clean("Fallout: Complete Second Season") == ("Fallout", None, True)
    page = ("<li><strong>Preorder</strong></li>\n<h3>Dec. 1, 2026</h3>\n<li><strong>Alien (1979)</strong></li>\n"
            "<li><strong>Late (2025)</strong> (pushed to 12/8/26)</li>")
    assert sorted(s.parse_hdreport(page, d(1), d(31))) == [(d(1), "[hd-report] Alien (1979)"), (d(8), "[hd-report] Late (2025)")]
    assert s.numbers("Rocky II") == s.numbers("Rocky 2") != s.numbers("Rocky IV")


def test_rolling_window(w):
    import scrape_to_mdblist as s
    assert s.start_date(d(5)) == dt.date(2026, 1, 1)
    assert s.start_date(dt.date(2027, 3, 10)) == dt.date(2026, 4, 1)


def test_releases_com_reader_exact_days_only(w):
    import scrape_to_mdblist as s
    page = """Title: Upcoming 4K Blu-ray TV series & movies January  2027 - Release Calendar
Markdown Content:
# Upcoming 4K Blu-ray TV series & movies January 2027- Next month
## 11th 11th In 37 days
[![Image 1](https://cdn.releases.com/img/a.jpg/200)](https://www.releases.com/p/the-social-reckoning)[The Social Reckoning](https://www.releases.com/p/the-social-reckoning)
4K Blu-ray
17
## 26th 26th In 52 days
[Anticipated![Image 6](https://cdn.releases.com/img/b.jpg/200)](https://www.releases.com/p/clayface)[Clayface](https://www.releases.com/p/clayface)
4K Blu-ray
61
[![Image 7](https://cdn.releases.com/img/c.jpg/200)](https://www.releases.com/p/house-of-the-dragon-season-3)[House of the Dragon Season 3](https://www.releases.com/p/house-of-the-dragon-season-3)
4K Blu-ray
## Estimated January 2027 Estimated January 2027 Next month
[![Image 12](https://cdn.releases.com/img/d.jpg/200)](https://www.releases.com/p/tony)[Tony](https://www.releases.com/p/tony)
4K Blu-ray
5
[Dec •](https://www.releases.com/calendar/x)[Feb 2027](https://www.releases.com/calendar/y)"""
    got = s.parse_releases(page, 2027, 1)
    assert got == [(dt.date(2027, 1, 11), "[releases.com] The Social Reckoning"),
                   (dt.date(2027, 1, 26), "[releases.com] Clayface"),
                   (dt.date(2027, 1, 26), "[releases.com] House of the Dragon Season 3")]   # 'Tony' (estimated) left out


def test_attention_file_for_issue_alerts(w):
    w.joblo = {f"2026-{m:02d}": [(d(1, m), f"Film {m} (4K)")] for m in range(1, 12)}
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(2), "Unknown Thing (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), **{f"Film {m}": movie(f"ttM{m}") for m in range(1, 12)}}
    w.run()
    assert "Unknown Thing" in (w.tmp / "attention.md").read_text()
    w.tmdb_db["Unknown Thing"] = movie("tt2")
    c = w.cache
    c["Unknown Thing (4K)"]["checked"] = "2026-01-01"     # due for a recheck
    (w.tmp / "cache.json").write_text(json.dumps(c))
    w.run()
    assert (w.tmp / "attention.md").read_text() == ""     # all fine -> the alert issue gets closed


def test_day_by_day_across_month_ends_lists_stay_correct(w):
    """Many runs across month boundaries (days skipped too): the 12-month list always holds exactly the window,
    the all-time list exactly what came before it, they never overlap, and both are newest first after a rebuild."""
    w.have = {"1", "2", "3"}
    dates = {}
    for i, day in enumerate(["2025-10-15", "2025-12-02", "2026-01-06", "2026-01-27", "2026-02-10", "2026-03-03",
                             "2026-06-16", "2026-11-24", "2026-12-08", "2026-12-29", "2027-01-12", "2027-02-02",
                             "2027-03-02"]):
        name = f"Film {chr(65 + i)}"
        w.calendar.append((name + " 4K", day[:4], day))
        w.tmdb_db[name] = movie(f"tt{chr(65 + i)}", year=int(day[:4]))
        dates[f"tt{chr(65 + i)}"] = day
    w.tmdb_db["Rolling Show"] = show("ttS", year=2019)
    w.calendar.append(("Rolling Show: Season 1 4K", "2019", "2025-11-11"))
    dates["ttS"] = "2025-11-11"
    for today in ["2026-12-05", "2026-12-31", "2027-01-01", "2027-01-02", "2027-01-20", "2027-02-03", "2027-02-04",
                  "2027-03-01", "2027-03-02"]:
        w.run(today=today)
        t = dt.date.fromisoformat(today)
        start = dt.date(t.year - (t.month <= 11), (t.month - 12) % 12 + 1, 1).isoformat()   # first day, 11 months back
        cutoff = (t + dt.timedelta(days=9)).isoformat()
        latest, alltime = w.ids("1"), w.ids("3")
        assert not set(latest) & set(alltime), today
        assert set(latest) == {k for k, v in dates.items() if start <= v <= cutoff}, today
        assert set(alltime) == {k for k, v in dates.items() if v < start}, today
        assert latest == sorted(latest, key=lambda k: dates[k], reverse=True), today
        if today.endswith(("-01", "-03")) or today == "2026-12-05":     # first run of a month: rebuilt in order
            assert alltime == sorted(alltime, key=lambda k: dates[k], reverse=True), today


def test_same_film_twice_from_one_site_keeps_its_first_4k_date_and_ages_out_on_time(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Film R 4K", "2026", "2026-01-06"), ("Film R 4K Steelbook", "2026", "2026-12-08"),
                  ("Base 4K", "2026", "2026-12-01")]
    w.tmdb_db = {"Film R": movie("ttR", year=2026), "Base": movie("ttB", year=2026)}
    w.run()
    assert "2026-01-06 — [blu-ray.com] Film R (2026)" in w.summary     # listed at its first 4K release
    w.run(today="2027-02-03")                                          # January 2026 has left the window
    assert "ttR" not in w.ids("1") and "ttR" in w.ids("3")


def test_by_default_a_disc_goes_in_the_day_before_it_is_out(w):
    w.joblo["2026-12"] = [(d(8), "Out Today (4K)"), (d(9), "Out Tomorrow (4K)"), (d(10), "Out In Two Days (4K)")]
    w.tmdb_db = {"Out Today": movie("tt81"), "Out Tomorrow": movie("tt82"), "Out In Two Days": movie("tt83")}
    w.run(today="2026-12-08", LOOKAHEAD_DAYS="")
    assert sorted(w.ids("1")) == ["tt81", "tt82"]


def test_releases_show_up_a_week_ahead(w):
    w.calendar = [("Soon 4K", "2026", "2026-12-11"), ("Later 4K", "2026", "2026-12-12")]
    w.tmdb_db = {"Soon": movie("ttSoon", year=2026), "Later": movie("ttLater", year=2026)}
    w.run()                                            # 5 December: today and the next 6 days
    assert w.ids("1") == ["ttSoon"]
    w.run(today="2026-12-06")                          # a day later, the next one comes in
    assert w.ids("1") == ["ttLater", "ttSoon"]


def test_a_half_loaded_page_never_drops_a_release_that_is_already_out(w):
    w.calendar = [("Out Already 4K", "2026", "2026-10-27"), ("Also Out 4K", "2026", "2026-11-03"),
                  ("Coming Soon 4K", "2026", "2026-12-08")]
    w.tmdb_db = {"Out Already": movie("ttOA", year=2026), "Also Out": movie("ttAO", year=2026),
                 "Coming Soon": movie("ttCS", year=2026)}
    w.run()
    assert set(w.ids("1")) == {"ttOA", "ttAO", "ttCS"}
    w.calendar = [("Also Out 4K", "2026", "2026-11-03")]      # October's page loads only partly, December's not at all
    w.run(today="2026-12-06")
    assert "ttOA" in w.ids("1")                               # already out: kept
    assert "ttCS" not in w.ids("1")                           # not out yet: its date may really have moved


def test_bluray_list_keeps_titles_past_12_months_until_a_4k_comes_out(w):
    w.have = {"1", "2", "3"}
    w.calendar = [("Old Favourite", "2025", "2026-01-13"), ("Other Film", "2025", "2026-01-20"),
                  ("Base 4K", "2026", "2026-12-01")]
    w.tmdb_db = {"Old Favourite": movie("ttOF", year=2025), "Other Film": movie("ttOT", year=2025),
                 "Base": movie("ttB", year=2026)}
    w.run()
    assert w.ids("2") == ["ttOT", "ttOF"]
    w.run(today="2027-02-03")                                  # January 2026 is past the 12 months...
    assert w.ids("2") == ["ttOT", "ttOF"]                      # ...but the Blu-ray titles stay
    w.calendar.append(("Old Favourite 4K", "2025", "2027-02-02"))   # now it comes out on 4K
    w.run(today="2027-02-04")
    assert w.ids("2") == ["ttOT"]                              # gone from the Blu-ray list...
    assert "ttOF" in w.ids("1")                                # ...and in Latest 4K instead
    assert "moved to the 4K list" in w.summary


def test_day_by_day_bluray_list_grows_and_never_overlaps_a_4k_list(w):
    w.have = {"1", "2", "3"}
    bd = {"ttB1": "2026-01-06", "ttB2": "2026-02-10", "ttB3": "2026-06-16", "ttB4": "2026-12-01", "ttB5": "2027-01-12"}
    for i, (imdb, day) in enumerate(bd.items()):
        w.calendar.append((f"Disc {i}", "2020", day))
        w.tmdb_db[f"Disc {i}"] = movie(imdb, year=2020)
    w.tmdb_db["Base"] = movie("ttBase", year=2026)
    w.calendar.append(("Base 4K", "2026", "2026-12-02"))
    for today in ["2026-12-05", "2027-01-01", "2027-01-20", "2027-02-03", "2027-03-01"]:
        if today == "2027-02-03":                                   # Disc 1 comes out on 4K
            w.calendar.append(("Disc 1 4K", "2020", "2027-02-02"))
        w.run(today=today)
        cutoff = (dt.date.fromisoformat(today) + dt.timedelta(days=6)).isoformat()
        want = {k for k, v in bd.items() if v <= cutoff} - ({"ttB2"} if today >= "2027-02-03" else set())
        blu = w.ids("2")
        assert set(blu) == want, today                              # grows; leaves only when a 4K comes out
        assert blu == sorted(blu, key=lambda k: bd[k], reverse=True), today
        assert not set(blu) & (set(w.ids("1")) | set(w.ids("3"))), today


# ---------------------------------------------------------------- VOD list
def vod(title, digital, votes=5000, year=2026, **k):
    return {"title": title, "digital": digital if isinstance(digital, list) else [digital], "votes": votes,
            "year": year, **k}


def test_vod_list_holds_first_time_home_releases_anywhere_of_the_last_30_days_newest_first(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt901": vod("Wildwood", "2026-12-08"),
             "tt902": vod("Older Hit", "2026-11-20"),
             "tt903": vod("Too Old", "2026-11-01"),                              # out more than 30 days ago
             "tt904": vod("Back Again", ["2025-03-01", "2026-12-01"]),         # first on VOD last year
             "tt905": vod("Small Film", "2026-12-02", votes=120),              # not popular (IMDb votes)
             "tt906": vod("Netflix Film", "2026-12-03", cinema=False, on="Netflix"),   # any service counts
             "tt907": vod("The Gallerist", [], abroad={"GB": "2026-12-04"}),   # Netflix outside the US: counts
             "tt910": vod("Out Abroad First", "2026-12-07", abroad={"GB": "2026-10-01"}),   # first anywhere: October
             "tt908": vod("Old Classic", "2026-12-05", votes=5000, year=1983),  # old film: TMDB's date is a slip
             "tt909": vod("Last Year's Film", "2026-12-06", votes=1400, year=2025),
             "tt911": vod("Few IMDb Votes", "2026-12-06", votes=900)}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.exit is None
    assert w.ids("4") == ["tt901", "tt909", "tt907", "tt906", "tt902"]
    assert "### VOD list — Latest VOD Releases" in w.summary
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.calls == 0                                      # nothing changed: no MDBList calls
    w.run(today="2026-12-20", VOD_LIVE="1")                  # "Older Hit" is now more than 30 days old
    assert w.ids("4") == ["tt901", "tt909", "tt907", "tt906"]
    assert "older than 30 days" in w.summary


def test_vod_list_is_preview_only_until_switched_on(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt901": vod("Wildwood", "2026-12-08")}
    w.run(today="2026-12-08")
    assert w.ids("1") == ["tt1"] and w.ids("4") == [] and "VOD" not in w.summary


def test_vod_list_missing_on_mdblist_never_breaks_the_other_lists(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt901": vod("Wildwood", "2026-12-05")}
    w.run(VOD_LIVE="1")
    assert w.exit is None and w.ids("1") == ["tt1"] and w.ids("4") == []
    assert "create a static list named 'Latest VOD Releases'" in w.summary


def test_vod_tmdb_failing_leaves_the_vod_list_alone(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt901": vod("Wildwood", "2026-12-05")}
    w.run(VOD_LIVE="1")
    assert w.ids("4") == ["tt901"]
    w.vod = None                                              # TMDB answers nothing sensible: an error
    w.run(today="2026-12-06", VOD_LIVE="1")
    assert w.ids("4") == ["tt901"]


def test_vod_release_site_adds_a_film_tmdb_has_not_dated_yet_but_never_an_old_vod_film(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Klara and the Sun": movie("tt921", year=2026),
                 "Back Again": movie("tt922", year=2026), "Old Film": movie("tt923", year=1999)}
    w.vod = {"tt921": vod("Klara and the Sun", []),                       # TMDB: no digital date yet
             "tt922": vod("Back Again", "2026-06-02"),                    # TMDB: on VOD since June
             "tt923": vod("Old Film", [], year=1999)}
    w.digital = [("Klara and the Sun", "2026", "2026-12-08"), ("Back Again", "2026", "2026-12-08"),
                 ("Old Film", "1999", "2026-12-08"), ("Some Show: Season 2", "2026", "2026-12-08")]
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt921"]


def test_vod_date_is_the_earliest_any_source_gives_and_imdb_down_leaves_the_list_alone(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Wildwood": movie("tt901", year=2026)}
    w.vod = {"tt901": vod("Wildwood", "2026-12-08")}
    w.digital = [("Wildwood", "2026", "2026-12-04")]          # a site has it out earlier than TMDB says
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt901"]
    assert "| 2026-12-04 | Wildwood (2026)" in w.summary
    w.imdb_down = True
    w.vod["tt902"] = vod("New One", "2026-12-08")
    w.run(today="2026-12-09", VOD_LIVE="1")
    assert w.ids("4") == ["tt901"]                            # IMDb unreadable: the VOD list is left as it is


def test_vod_a_streaming_service_s_own_film_goes_in_on_day_one_without_votes(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    out = {"abroad": {"GB": "2026-12-08"}, "cinema": False, "votes": 0}
    w.vod = {"tt931": vod("Netflix Original", [], on="Netflix", **out),
             "tt932": vod("Netflix Doc", [], on="Netflix", doc=True, **out),
             "tt933": vod("Netflix Stand-up", [], on="Netflix", standup=True, **out),
             "tt934": vod("Cinema Film On Netflix", "2026-12-08", votes=0, on="Netflix"),   # was in cinemas first
             "tt935": vod("Small Service Film", [], on="Tubi", **out),
             "tt936": vod("Bought-in Film On Netflix", [], on="Netflix", original=False, **out),   # not its own film
             "tt937": vod("Netflix Holiday Special", [], on="Netflix", runtime=44, **out)}         # not feature length
    w.run(DOC_AUTO_SERVICES="", today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt931"]                    # its documentary isn't named after anyone in it: not day one


def test_whats_on_netflix_reader_keeps_films_and_knows_originals(w):
    s = w.run().s
    page = ('<section class="won-upcoming__day" data-release-day="2026-12-13"><ul>'
            '<article class="won-upcoming__card" data-release-origin="licensed" data-release-kind="series" data-release-title="good morning starto">'
            '<article class="won-upcoming__card" data-release-origin="original" data-release-kind="movie" data-release-title="the big heist">'
            '</ul></section><section class="won-upcoming__day" data-release-day="2026-12-18">'
            '<article class="won-upcoming__card" data-release-origin="licensed" data-release-kind="movie" data-release-title="old hit">')
    assert s.parse_whats_on_netflix(page) == [(d(13), "the big heist", None, True), (d(18), "old hit", None, False)]


def test_vod_film_goes_in_the_day_before_it_drops_never_earlier(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt941": vod("Out Tomorrow", "2026-12-09"), "tt942": vod("Out In Two Days", "2026-12-10")}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt941"]
    w.run(today="2026-12-09", VOD_LIVE="1")
    assert w.ids("4") == ["tt942", "tt941"]


def test_vod_leaves_out_concerts_wrestling_and_tv_specials_but_lets_in_a_festival_film(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt951": vod("Alan Jackson: The Last Show", "2026-12-05"),
             "tt952": vod("WWE Survivor Series: WarGames 2026", "2026-12-05"),
             "tt953": vod("The JLO Show", "2026-12-05"),
             "tt954": vod("Pop Star Live", "2026-12-05", keywords=["concert film"]),
             "tt955": vod("Festival Film", "2026-12-05", year=2024),                          # premiered 2024
             "tt956": vod("TV Christmas Film", "2026-12-05", year=2025, aired="2025-11-20"),  # on TV last year
             "tt957": vod("The Truman Show Again", "2026-12-05", keywords=["satire"]),
             "tt958": vod("Festival Disc Film", "2026-12-05", year=2024, disc="2025-06-01"),  # on disc (TMDB)
             "tt959": vod("Eureka", "2026-12-05", year=2024, bluray="2025-08-26"),     # on disc (blu-ray.com only)
             "tt960": vod("Disc Next Week", "2026-12-05", bluray="2026-12-15")}       # disc to come: fine
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert sorted(w.ids("4")) == ["tt955", "tt957", "tt960"]
    n = len(w.br_searches)
    w.run(today="2026-12-09", VOD_LIVE="1")                    # a disc found is remembered: not searched again
    assert not any("Eureka" in u for u in w.br_searches[n:])


def test_vod_lets_in_a_well_known_foreign_cinema_film_asia_needs_25k_and_south_asia_never(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt971": vod("French Hit", "2026-12-05", votes=12000, lang="fr", country="FR"),
             "tt972": vod("French Small", "2026-12-05", votes=9000, lang="fr", country="FR"),
             "tt973": vod("Korean Hit", "2026-12-05", votes=50000, lang="ko", country="KR"),   # US cinema first
             "tt975": vod("Korean Middling", "2026-12-05", votes=20000, lang="ko", country="KR"),
             "tt976": vod("Hindi Blockbuster", "2026-12-05", votes=90000, lang="hi", country="IN"),
             "tt974": vod("Spanish Streaming Film", "2026-12-05", votes=40000, lang="es", country="ES", cinema=False)}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert sorted(w.ids("4")) == ["tt971", "tt973"]


def test_vod_smaller_services_own_films_go_in_on_day_one_only_with_a_known_lead_sky_and_amc_need_nothing(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.stars = {"Big Star"}          # 3+ well-known films/shows
    w.vod = {"tt981": vod("Sky Original", "2026-12-07", votes=0, cinema=False, on="Sky Cinema"),
             "tt982": vod("Shudder Star", "2026-12-05", votes=40, cinema=False, on="Shudder", cast=["Big Star"]),
             "tt983": vod("Shudder Hit Nobody", "2026-12-05", votes=9000, cinema=False, on="Shudder", cast=["Nobody"]),
             "tt984": vod("Roku New", "2026-12-07", votes=2, cinema=False, on="The Roku Channel"),
             "tt985": vod("Lionsgate Film", "2026-12-05", votes=40, cinema=False, on="Lionsgate"),
             "tt987": vod("AMC+ Original", "2026-12-06", votes=0, cinema=False, on="AMC+"),
             "tt988": vod("Sky Deutschland Film", "2026-12-04", votes=0, cinema=False, on="Sky Deutschland"),
             "tt989": vod("Skydance Film", "2026-12-04", votes=0, cinema=False, on="Skydance Media")}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt981", "tt987", "tt982", "tt988"]


def test_vod_a_tubi_original_needs_a_lead_in_2_well_known_titles_others_3(w, monkeypatch):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.stars = {"Siena Agudong"}
    w.vod = {"tt990": vod("Sidelined 3", "2026-12-06", votes=268, cinema=False, on="Tubi", cast=["Siena Agudong"]),
             "tt993": vod("Tubi Nobody", "2026-12-06", votes=300, cinema=False, on="Tubi", cast=["Nobody"]),
             "tt994": vod("Shudder Two", "2026-12-06", votes=300, cinema=False, on="Shudder", cast=["Siena Agudong"])}
    w.two = {"Siena Agudong"}       # in exactly 2 well-known films/shows
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt990"]


def test_vod_a_pickup_on_a_major_service_goes_in_on_day_one_only_with_a_known_actor(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.stars = {"Natalie Portman"}
    w.vod = {"tt991": vod("The Gallerist", "2026-12-04", votes=0, cinema=False, note="Netflix", on="Netflix", original=False,
                          cast=["Natalie Portman", "Somebody"]),
             "tt992": vod("Sidelined 3", "2026-12-04", votes=256, cinema=False, note="Prime Video",
                          cast=["Unknown A", "Unknown B"]),
             "tt993": vod("KILL/SAVE", "2026-12-04", votes=351, cinema=False, note="Prime Video",
                          cast=["Eric Goode"])}           # big films, but only bit parts: not a known actor
    w.bit_parts = {"Eric Goode"}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt991"]


def test_vod_summary_shows_the_next_7_days_split_cinema_and_streaming_and_each_film_s_kind(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt995": vod("Out Now Cinema", "2026-12-05"),                                   # cinema 2026-01-01
             "tt996": vod("Next Week Cinema", "2026-12-12"),
             "tt997": vod("Next Week Netflix", "2026-12-13", votes=0, cinema=False, on="Netflix"),
             "tt998": vod("Too Far Off", "2026-12-20")}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt995"]                                  # coming films are shown, not added
    assert "- 2026-12-05 — Out Now Cinema (2026) — Cinema → VOD" in w.summary
    assert "Coming in the next 7 days — Cinema → VOD (1)" in w.summary
    assert "- 2026-12-12 — Next Week Cinema (2026) — *goes in the day before*" in w.summary
    assert "Coming in the next 7 days — Streaming (1)" in w.summary
    assert "- 2026-12-13 — Next Week Netflix (2026) — Streaming (Netflix) — *goes in on the day*" in w.summary
    assert "Too Far Off" not in w.summary


def test_summary_shows_each_list_s_next_7_days_out_soon_and_leaving(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)"), (d(12), "Heat (4K)")]
    w.joblo["2025-12"] = [(dt.date(2025, 12, 3), "Old Disc (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "Heat": movie("tt2"), "Old Disc": movie("tt3")}
    w.run(today="2026-12-08", MONTHS_BACK="13")
    assert "**Out in the next 7 days — already in the list (1):**" in w.summary and "- 2026-12-12 — Heat" in w.summary
    assert "**Leaving in the next 7 days (0):**" in w.summary


def test_summary_shows_what_leaves_the_4k_list_when_a_new_month_starts_within_7_days(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.joblo["2026-01"] = [(dt.date(2026, 1, 15), "January Disc (4K)")]
    w.tmdb_db = {"Alien": movie("tt1"), "January Disc": movie("tt3")}
    w.run(today="2026-12-28")
    assert "**Leaving in the next 7 days (1):**" in w.summary
    assert "- leaves 2027-01-01 — 2026-01-15 — January Disc" in w.summary


def test_vod_summary_shows_films_ageing_out_within_7_days(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt961": vod("Old Soon", "2026-11-11"), "tt962": vod("Fresh", "2026-12-05")}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert "- leaves 2026-12-11 — 2026-11-11 — Old Soon (2026)" in w.summary
    assert "— Fresh (2026)" not in w.summary.split("Leaving in the next 7 days")[1]


def test_vod_a_major_studio_s_straight_to_vod_film_goes_in_on_day_one_its_dtv_arm_does_not(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt1001": vod("Batman: Knightfall Part 2", "2026-12-08", votes=0, cinema=False,
                           makers=["Warner Bros. Animation", "DC Entertainment"]),
             "tt1002": vod("Bring It On Again Again", "2026-12-08", votes=0, cinema=False,
                           makers=["Universal 1440 Entertainment"]),
             "tt1003": vod("Studio Cinema Flop", "2026-12-08", votes=10, makers=["Warner Bros. Pictures"])}   # cinema first
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt1001"]
    assert "Straight to VOD (Warner Bros.)" in w.summary


def test_vod_a_coming_film_without_votes_shows_waiting_for_votes_not_not_popular(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt1004": vod("Cinema Next Week", "2026-12-12", votes=12),
             "tt1005": vod("Indie Next Week", "2026-12-12", votes=12, cinema=False)}     # straight to VOD: out
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert "- 2026-12-12 — Cinema Next Week (2026) — *needs 1,000 IMDb votes by its release day, or it never goes in (12 so far)*" in w.summary
    assert "Indie Next Week" not in w.summary


def test_vod_a_non_english_streaming_film_goes_in_with_1000_trakt_lists(w):
    w.have.add("4")
    w.vod = {"tt1110": vod("Troll 3", "2026-12-08", votes=0, cinema=False, lang="no", on="Netflix"),
             "tt1111": vod("Small Norwegian Film", "2026-12-08", votes=0, cinema=False, lang="no", on="Netflix"),
             "tt1112": vod("Hindi Netflix Film", "2026-12-08", votes=0, cinema=False, lang="hi", on="Netflix")}
    w.vod["tt1113"] = vod("Anime Film", "2026-12-08", votes=0, cinema=False, lang="ja", on="Netflix", anime=True)
    w.vod["tt1114"] = vod("Old Norwegian Classic", "2026-12-08", votes=0, cinema=False, lang="no", on="Netflix",
                          year=2025)
    w.vod["tt1115"] = vod("Concert Doc Out Before", "2026-12-08", votes=0, cinema=False, doc=True, on="Netflix",
                          disc="2025-05-01")
    w.trakt = {"tt1110": 2358, "tt1111": 400, "tt1112": 5000,   # South Asian films never (owner)
               "tt1113": 9000, "tt1114": 9000, "tt1115": 9000}  # nor anime, nor a doc out at home before
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")
    assert w.ids("4") == ["tt1110", "tt1114"]               # 2025 counts as new (a year back)
    w.vod["tt1114"]["year"] = 2019
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")
    assert "tt1114" in w.ids("4")              # owner, 12 Dec: once listed it stays its 30 days (only vod_skip removes)
    w.fixes["vod_skip"] = ["tt1114"]
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")
    assert "tt1114" not in w.ids("4")


def test_vod_a_cinema_film_short_of_votes_on_release_day_never_goes_in_later(w):
    w.have.add("4")
    w.vod = {"tt1006": vod("Mary Magnum: Jiu-Jitsu Nun", "2026-12-05", votes=50),
             "tt1007": vod("Big Cinema Film", "2026-12-05", votes=5000)}
    w.run(today="2026-12-05", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1007"]
    w.vod["tt1006"]["votes"] = 3000                              # it gets its votes later: still out (owner)
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1007"]
    assert "1 × VOD: not popular" in w.summary
    w.vod["tt1008"] = vod("Found Late", "2026-12-02", votes=5000)   # first seen 6 days after its release: out
    w.vod["tt1009"] = vod("Out Yesterday", "2026-12-07", votes=5000)   # a day late (a missed night): fine
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert sorted(w.ids("4")) == ["tt1007", "tt1009"]


def test_vod_votes_are_only_for_cinema_films_a_straight_to_vod_hit_without_a_studio_or_service_stays_out(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt1006": vod("Cinema Hit", "2026-12-05", votes=5000),
             "tt1007": vod("Rental Hit", "2026-12-05", votes=5000, cinema=False)}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt1006"]


def test_vod_a_documentary_goes_in_with_critic_reviews_not_fame_and_wikipedia_is_never_asked(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt1010": vod("Rob Lowe: The Outsider", "2026-12-08", votes=0, cinema=False, doc=True, note="Hulu",
                           on="Hulu", original=False, cast=["Rob Lowe"]),
             "tt1011": vod("Small Local Doc", "2026-12-08", votes=0, cinema=False, doc=True, note="Hulu", on="Hulu",
                           cast=["A Detective"])}
    w.critics = {"tt1010": 12, "tt1011": 2}
    w.famous = {"A Detective": 50_000_000}                    # Wikipedia would say famous: never asked
    w.run(today="2026-12-08", VOD_LIVE="1", VOD_CRITIC_REVIEWS="10")
    assert w.ids("4") == ["tt1010"]


def test_vod_a_service_s_own_film_with_only_a_limited_cinema_run_first_is_streaming_not_cinema(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt1020": vod("The Mosquito Bowl", "2026-11-25", votes=11611, cinema=False, limited="2026-11-13",
                           on="Netflix")}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt1020"]
    assert "The Mosquito Bowl (2026) — Limited cinema → Streaming (Netflix)" in w.summary


def test_vod_limited_in_the_us_then_netflix_is_streaming_even_if_wide_in_other_countries(w):
    w.have.add("4")
    w.stars = {"Famous Lead"}
    w.vod = {"tt1023": vod("Ray Gunn", "2026-12-08", votes=0, cinema=False, limited="2026-12-04",
                           wide_abroad={"AU": "2026-12-03", "DE": "2026-12-03"}, note="Netflix", on="Netflix",
                           original=False, cast=["Famous Lead"]),
             "tt1024": vod("Wide Abroad Only", "2026-12-08", votes=0, cinema=False,
                           wide_abroad={"AU": "2026-12-03"}, note="Netflix", on="Netflix", original=False,
                           cast=["Famous Lead"])}                  # no US/UK run: judged by Australia's wide one
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1023"]
    assert "Limited cinema → Streaming (Netflix)" in w.summary


def test_vod_a_limited_cinema_run_then_a_service_that_didn_t_make_it_is_also_limited_cinema_to_streaming(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.stars = {"Famous Lead"}
    w.vod = {"tt1023": vod("Netflix With Star After Limited", "2026-11-26", votes=0, cinema=False,
                           limited="2026-11-13", note="Netflix", on="Netflix", original=False, cast=["Famous Lead"]),
             "tt1021": vod("Pickup After Limited", "2026-11-25", votes=11611, cinema=False, limited="2026-11-13",
                           note="Netflix"),
             "tt1022": vod("Small Pickup After Limited", "2026-11-25", votes=300, cinema=False, limited="2026-11-13",
                           note="Netflix")}
    w.run(today="2026-12-08", VOD_LIVE="1")
    assert w.ids("4") == ["tt1023", "tt1021"]          # with a known lead: day one; else votes, as a cinema film
    assert "Netflix With Star After Limited (2026) — Limited cinema → Streaming (Netflix)" in w.summary
    assert "Pickup After Limited (2026) — Limited cinema → Streaming (Netflix)" in w.summary


def test_the_midday_run_only_refreshes_the_vod_list_and_does_nothing_until_vod_is_live(w):
    w.have.add("4")
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    w.vod = {"tt1030": vod("Midday Film", "2026-12-08")}
    w.run(today="2026-12-08", VOD_ONLY="1")                    # not live yet: nothing at all
    assert w.ids("4") == [] and w.ids("1") == []
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1030"]
    assert w.ids("1") == []                                    # the 4K list is left alone
    assert "### VOD list" in w.summary and "### 4K list" not in w.summary


def test_a_failed_run_leaves_todays_backup_times_free_to_try_again(w):
    w.joblo["2026-12"] = [(d(1), f"Film {i} (4K)") for i in range(20)]
    w.tmdb_down = True
    w.run()
    assert "TMDB failed" in w.exit
    assert "__last_run__" not in json.loads((w.tmp / "cache.json").read_text())   # the 02:17 backup runs
    w.tmdb_down = False
    w.have.add("4")
    w.vod = {"tt1030": vod("Midday Film", "2026-12-08")}
    w.tmdb_down = True
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert "__last_vod_run__" not in json.loads((w.tmp / "cache.json").read_text())   # the 14:23 backup runs
    w.tmdb_down = False
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1030"]
    assert "__last_vod_run__" in json.loads((w.tmp / "cache.json").read_text())


def test_an_all_clear_midday_run_never_closes_the_nightly_runs_alert(w):
    w.have.add("4")
    w.vod = {"tt1030": vod("Midday Film", "2026-12-08")}
    (w.tmp / "attention.md").write_text("- something the nightly run found\n")
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1030"]
    assert (w.tmp / "attention.md").read_text() == "- something the nightly run found\n"


def test_vod_a_film_with_no_english_title_on_tmdb_gets_mdblists(w):
    w.have.add("4")
    w.vod = {"tt1040": vod("לשבור את ספנסר מתיוס", "2026-12-08", votes=0, cinema=False, doc=True,
                           note="Disney+", on="Disney+", original=False, cast=["Spencer Matthews"])}
    w.trakt = {"tt1040": 1400}
    w.mdb_titles = {"tt1040": "Breaking Spencer Matthews"}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")
    assert w.ids("4") == ["tt1040"]
    assert "Breaking Spencer Matthews (2026)" in w.summary and "ספנסר" not in w.summary
    w.mdb_titles = {}
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")   # remembered: no lookup needed again
    assert "Breaking Spencer Matthews (2026)" in w.summary


def test_vod_a_film_kept_off_in_fixes_json_is_removed_and_stays_out(w):
    w.have.add("4")
    w.vod = {"tt1050": vod("Keep Me", "2026-12-05"), "tt1051": vod("Drop Me", "2026-12-04")}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1050", "tt1051"]
    w.fixes["vod_skip"] = ["tt1051"]
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1050"]
    assert "kept off by you (fixes.json vod_skip)" in w.summary


def test_vod_a_documentary_goes_in_only_with_1000_trakt_lists_wherever_it_streams(w):
    w.have.add("4")
    def doc(t, svc, cast=("Someone Else",), **k):
        return vod(t, "2026-12-08", votes=0, cinema=False, doc=True, note=svc, on=svc, original=False,
                   cast=list(cast), **k)
    w.people = ["Justin Timberlake", "Courtney Love"]
    w.fame = {"Justin Timberlake": 90, "Courtney Love": 40, "Michael Moore": 60, "Tyson Fury": 70, "Melania Trump": 110, "Louis Theroux": 30, "Darius Rucker": 18, "Derek Hough": 40}
    w.vod = {"tt1060": doc("Darius Rucker: They Called Me Hootie", "Disney+", cast=["Darius Rucker"]),   # not big
             "tt1069": doc("Louis Theroux: Inside the Manosphere", "Netflix", cast=["Louis Theroux", "HSTikkyTokky"]),
             "tt1070": doc("A Hulu-Made Doc", "Hulu", cast=["Melania Trump"]),          # Hulu: not a big service
             "tt1071": doc("Fight Night", "Netflix", directors=["Michael Moore"]),       # by a famous maker
             "tt1072": doc("Small Doc", "Netflix", directors=["Nobody Known"]),
             "tt1073": doc("Timberlake", "Apple TV+", cast=()),                 # no cast yet: found by name
             "tt1074": doc("Love Hurts", "Netflix", cast=()),                  # "Love" is no person
             "tt1061": doc("Tyson Fury", "Prime Video", cast=["Paris Fury", "Tyson Fury"]),
             "tt1062": doc("MELANIA the Series", "Apple TV+", cast=["Melania Trump"]),
             "tt1066": doc("The Symphony of Dance", "Disney+", cast=["Derek Hough"]),   # not named after him: out
             "tt1067": doc("World War II: Behind Enemy Lines", "Netflix", cast=["Dan Snow"]),
             "tt1063": doc("Jane Starr", "Max", cast=["Jane Starr"]),      # Max: not day one (owner)
             "tt1064": doc("A Hulu Doc", "Hulu"),
             "tt1068": doc("Witch Farm", "Netflix"),
             "tt1065": doc("Joe Rogan Live", "Netflix", keywords=["podcast"], cast=["Joe Rogan"])}   # podcast: never
    w.critics = {"tt1063": 3, "tt1064": 14}                      # the Hulu one had critics: in
    w.trakt = {"tt1068": 1886, "tt1067": 495}                     # people waiting for it: in
    w.run(DOC_AUTO_SERVICES="", today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")
    assert sorted(w.ids("4")) == ["tt1068"]      # owner, 10 Dec: fame rule off, only 1,000+ Trakt lists
    w.run(DOC_AUTO_SERVICES="", today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x", VOD_FAME_WIKIS="20",
          NETFLIX_DOC_TRAKT="0")
    assert sorted(w.ids("4")) == ["tt1061", "tt1062", "tt1068", "tt1069", "tt1071", "tt1073"]
    #   switched back on: famous subject in the title (Tyson Fury, MELANIA, Louis Theroux) or a famous maker


def test_vod_netflix_documentaries_go_in_on_day_one(w):
    w.have.add("4")
    w.vod = {"tt1090": vod("A Netflix Doc", "2026-12-05", votes=0, cinema=False, doc=True, makers=["Netflix"],
                           cast=["A Narrator"]),
             "tt1091": vod("A Licensed Doc", "2026-12-05", votes=0, cinema=False, doc=True, note="Netflix",
                           on="Netflix", original=False, cast=["A Lawyer"]),
             "tt1092": vod("A Hulu Doc", "2026-12-05", votes=0, cinema=False, doc=True, note="Hulu", on="Hulu",
                           original=False, cast=["A Lawyer"]),
             "tt1093": vod("Joe Rogan Live", "2026-12-05", votes=0, cinema=False, doc=True, makers=["Netflix"],
                           keywords=["podcast"], cast=["Joe Rogan"])}
    w.trakt = {"tt1090": 120, "tt1091": 60, "tt1092": 120, "tt1093": 500}
    w.run(today="2026-12-05", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")
    assert sorted(w.ids("4")) == ["tt1090", "tt1091"]   # owner, 10 Dec: Netflix docs auto enter; podcasts never


def test_vod_a_netflix_documentary_needs_50_trakt_lists(w):
    w.have.add("4")
    w.vod = {"tt1094": vod("Basquiat Like", "2026-12-05", votes=0, cinema=False, doc=True, makers=["Netflix"],
                           cast=["A Friend"]),
             "tt1095": vod("Fury Like", "2026-12-05", votes=0, cinema=False, doc=True, makers=["Netflix"],
                           cast=["A Boxer"])}
    w.trakt = {"tt1094": 33, "tt1095": 57}
    w.run(today="2026-12-05", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")
    assert w.ids("4") == ["tt1095"]                    # owner, 11 Dec: 33 lists was trash
    assert "Netflix documentary on 33 Trakt lists by its release day, needs 50" in w.summary


def test_vod_true_crime_documentaries_also_need_trakt_lists(w):
    w.have.add("4")
    w.vod = {"tt1070": vod("American Murder: A Small Case", "2026-12-05", votes=0, cinema=False, doc=True, crime=True,
                           makers=["Netflix"], cast=["A Detective"]),
             "tt1071": vod("The Vanishing Trail", "2026-12-05", votes=0, cinema=False, doc=True,
                           keywords=["true crime"], makers=["Netflix"], cast=["A Sister"]),
             "tt1072": vod("A Licensed Crime Doc", "2026-12-05", votes=0, cinema=False, doc=True, crime=True,
                           note="Hulu", on="Hulu", original=False, cast=["A Lawyer"]),   # Hulu's: not day one
             "tt1073": vod("A Nature Doc", "2026-12-05", votes=0, cinema=False, doc=True, makers=["Netflix"],
                           cast=["A Narrator"]),
             "tt1074": vod("A Netflix Pickup Crime Doc", "2026-12-05", votes=0, cinema=False, doc=True, crime=True,
                           note="Netflix", on="Netflix", original=False, cast=["A Lawyer"]),
             "tt1075": vod("The Trials of Karen Read", "2026-12-05", votes=0, cinema=False, doc=True, crime=True,
                           makers=["Netflix"], cast=["Karen Read"])}
    w.trakt = {"tt1075": 1352, "tt1070": 332}
    w.run(DOC_AUTO_SERVICES="", today="2026-12-05", VOD_ONLY="1", VOD_LIVE="1", TRAKT_CLIENT_ID="x")
    assert sorted(w.ids("4")) == ["tt1075"]          # owner, 9 Dec: only docs popular on Trakt


def test_vod_a_documentary_critics_reviewed_before_it_streams_goes_in_but_later_reviews_dont_count(w):
    w.have.add("4")
    w.vod = {"tt1080": vod("Give Me the Thing!", "2026-12-08", votes=0, cinema=False, doc=True,
                           note="Hulu", on="Hulu", original=False, cast=["Semi Famous"]),   # 16 reviews: in
             "tt1081": vod("Small Doc", "2026-12-08", votes=0, cinema=False, doc=True,
                           note="Hulu", on="Hulu", original=False, cast=["Nobody"]),        # 3 reviews: out
             "tt1082": vod("Old Doc", "2026-11-20", votes=0, cinema=False, doc=True,
                           note="Hulu", on="Hulu", original=False, cast=["Nobody"])}         # out a while: never
    w.critics = {"tt1080": 16, "tt1081": 3, "tt1082": 40}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_CRITIC_REVIEWS="10")
    assert w.ids("4") == ["tt1080"]
    w.critics = {"tt1080": 16, "tt1081": 30, "tt1082": 40}   # reviews that came after it was out: too late
    w.run(today="2026-12-12", VOD_ONLY="1", VOD_LIVE="1", VOD_CRITIC_REVIEWS="10")
    assert w.ids("4") == ["tt1080"]


def test_vod_a_film_tmdbs_search_misses_one_night_stays_in_the_list(w):
    w.have.add("4")
    w.vod = {"tt1080": vod("On the Last Night", "2026-12-05", votes=0, cinema=False, note="Paramount+",
                           on="Paramount+", makers=["Paramount+"])}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1080"]
    w.vod["tt1080"]["hidden"] = True
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1080"]


def test_vod_a_film_let_in_by_hand_goes_in_while_it_is_in_its_30_days(w):
    w.have.add("4")
    w.vod = {"tt1090": vod("Avedon Like", "2026-12-01", votes=806, limited="2026-10-01", cinema=False,
                           doc=True, note="Hulu", on="Hulu", original=False, cast=["Someone"])}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == []
    w.fixes["vod_add"] = ["tt1090"]
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1090"]
    w.run(today="2027-01-05", VOD_ONLY="1", VOD_LIVE="1")     # past its 30 days: leaves as usual
    assert w.ids("4") == []


def test_vod_a_film_let_in_by_title_before_it_has_an_imdb_page(w):
    w.have.add("4")
    w.vod = {"tt1091": vod("Time for Teletubbies", "2026-12-01", votes=12, cinema=False,
                           doc=True, note="Hulu", on="Hulu", original=False, cast=["Someone"])}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == []
    w.fixes["vod_add"] = ["Time For Teletubbies"]
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1")
    assert w.ids("4") == ["tt1091"]


def test_vod_a_show_in_the_list_stays_when_tmdb_s_search_misses_it(w):
    w.have.add("4")
    w.tv = {"31": {"name": "Hamish Like", "seasons": [(1, "2026-12-05")]}}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.ids("4") == ["tt931"]
    w.tv["31"]["hidden"] = True
    w.run(today="2026-12-09", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.ids("4") == ["tt931"]


def test_vod_tv_new_series_and_seasons_follow_the_film_rules(w):
    w.have.add("4")
    w.tv = {"1": {"name": "Big Netflix Show", "seasons": [(1, "2026-12-05")]},
            "2": {"name": "Returning Hit", "seasons": [(1, "2024-05-01"), (2, "2026-12-06")], "network": "HBO",
                  "imdb_votes": 50000},
            "14": {"name": "Small Returning", "seasons": [(1, "2025-05-01"), (2, "2026-12-06")], "imdb_votes": 3000},
            "3": {"name": "Love Island Thing", "seasons": [(1, "2026-12-05")], "genres": [10764]},
            "15": {"name": "Squid Game: The Challenge", "seasons": [(1, "2026-12-05")], "genres": [10764]},
            "16": {"name": "Love Is Blind: South Africa", "seasons": [(1, "2026-12-05")], "genres": [10764]},
            "17": {"name": "I'm a Celebrity...Get Me Out of Here!", "seasons": [(26, "2026-12-05")], "genres": [10764],
                   "network": "ITV1", "imdb_votes": 12000},
            "18": {"name": "Love Is Blind", "seasons": [(9, "2026-12-05")], "genres": [10764], "imdb_votes": 15000},
            "4": {"name": "Star Wars: Little Jedi", "seasons": [(1, "2026-12-05")], "genres": [10762],
                  "network": "Disney+"},
            "5": {"name": "Tiny Toons Again", "seasons": [(1, "2026-12-05")], "genres": [10762]},
            "6": {"name": "Network Drama", "seasons": [(1, "2026-12-05")], "network": "NBC"},
            "7": {"name": "Murder in Town", "seasons": [(1, "2026-12-05")], "genres": [99, 80]},
            "8": {"name": "Old Show", "seasons": [(1, "2025-01-01")]},
            "9": {"name": "Tomorrow Show", "seasons": [(1, "2026-12-09")]},
            "10": {"name": "Next Week Show", "seasons": [(1, "2026-12-12")]},
            "11": {"name": "Macy's Thanksgiving Day Parade", "seasons": [(100, "2026-11-28")], "network": "Peacock"},
            "12": {"name": "Big Netflix Show Official Podcast", "seasons": [(2, "2026-12-05")]},
            "13": {"name": "My Next Guest", "seasons": [(7, "2026-12-05")], "genres": [10767]},
            "19": {"name": "Starz Returning", "seasons": [(1, "2022-05-01"), (3, "2026-12-05")], "network": "Starz",
                   "imdb_votes": 12583},                # no known lead needed: its votes decide
            "20": {"name": "Starz New", "seasons": [(1, "2026-12-05")], "network": "Starz"}}   # new: needs a lead
    w.run(DOC_AUTO_SERVICES="", today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert sorted(w.ids("4")) == sorted(["tt91", "tt92", "tt94", "tt915", "tt916", "tt917", "tt919"])
    assert "Tomorrow Show (2026) — TV series (Netflix) — *goes in on the day*" in w.summary   # streaming: on the day
    assert "Returning Hit (Season 2)" in w.summary and "TV season 2 (Max)" in w.summary
    assert "Next Week Show" in w.summary                       # coming up: shown, not added yet
    w.run(DOC_AUTO_SERVICES="", today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="0")   # TV off (the real runs, for now)
    assert all(not i.startswith("tt9") for i in w.ids("4"))


def test_vod_tv_big_channel_and_non_english_shows(w):
    w.have.add("4")
    w.tv = {"1": {"name": "Big ITV Show", "seasons": [(7, "2026-12-06")], "network": "ABC", "imdb_votes": 30000},
            "2": {"name": "Small ABC Show", "seasons": [(3, "2026-12-06")], "network": "ABC", "imdb_votes": 900},
            "3": {"name": "Money Raid", "seasons": [(3, "2026-12-05")], "lang": "es", "country": ["ES"],
                  "imdb_votes": 50000},
            "4": {"name": "Seoul Game", "seasons": [(3, "2026-12-05")], "lang": "ko", "country": ["KR"],
                  "imdb_votes": 20000},                                   # Asian: needs 25,000
            "5": {"name": "Brand New Foreign", "seasons": [(1, "2026-12-05")], "lang": "de", "country": ["DE"]},
            "8": {"name": "New Foreign With Star", "seasons": [(1, "2026-12-05")], "lang": "es", "country": ["ES"],
                  "cast": ["Famous Lead"]},
            "6": {"name": "Mumbai Show", "seasons": [(2, "2026-12-05")], "lang": "hi", "country": ["IN"],
                  "imdb_votes": 90000},
            "7": {"name": "Anime Show", "seasons": [(2, "2026-12-05")], "lang": "ja", "country": ["JP"],
                  "genres": [16], "imdb_votes": 90000}}
    w.stars = {"Famous Lead"}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert sorted(w.ids("4")) == ["tt91", "tt93", "tt98"]


def test_vod_britbox_own_film_and_show_go_in_on_day_one(w):
    w.have.add("4")
    w.vod = {"tt1100": vod("A BritBox Original", "2026-12-05", votes=0, cinema=False, makers=["BritBox"])}
    w.tv = {"1": {"name": "BritBox Drama", "seasons": [(1, "2026-12-05")], "network": "BritBox"}}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert sorted(w.ids("4")) == ["tt1100", "tt91"]
    assert "Streaming (BritBox)" in w.summary and "TV series (BritBox)" in w.summary


def test_vod_tv_a_new_bbc_show_goes_in_like_a_services_own(w):
    w.have.add("4")
    w.tv = {"1": {"name": "New BBC Drama", "seasons": [(1, "2026-12-05")], "network": "BBC One"},
            "2": {"name": "New NBC Drama", "seasons": [(1, "2026-12-05")], "network": "NBC"},   # needs a known lead
            "4": {"name": "I, Jack Wright", "seasons": [(2, "2026-12-05")], "network": "U&Alibi", "imdb_votes": 4371},
            "6": {"name": "Tiny ITV Returner", "seasons": [(4, "2026-12-05")], "network": "ITV1", "imdb_votes": 900},
            "5": {"name": "New C4 Drama", "seasons": [(1, "2026-12-05")], "network": "Channel 4"},
            "3": {"name": "New ITV Drama", "seasons": [(1, "2026-12-05")], "network": "ITV1"}}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert sorted(w.ids("4")) == ["tt91", "tt93", "tt94", "tt95"]
    assert "TV series (BBC)" in w.summary and "TV series (ITV)" in w.summary and "TV series (Channel 4)" in w.summary


def test_vod_tv_only_a_shows_newest_season_counts(w):
    w.have.add("4")
    w.tv = {"1": {"name": "Long Runner", "seasons": [(8, "2026-12-05"), (9, "2026-12-05"), (32, "2026-09-01")],
                  "imdb_votes": 50000}}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.ids("4") == []                       # its newest season (32) came out in September


def test_vod_a_documentary_whose_title_says_murder_is_true_crime(w):
    w.have.add("4")
    w.tv = {"1": {"name": "The Jigsaw Puzzle Murder", "seasons": [(1, "2026-12-05")], "genres": [99]},
            "2": {"name": "My Favorite Murder", "seasons": [(1, "2026-12-03")], "genres": [99, 80], "network": "HBO",
                  "cast": ["Karen K"], "role": "Self - Host", "keywords": ["true crime", "podcaster"]},
            "3": {"name": "Murder Tour Live", "seasons": [(1, "2026-12-03")], "genres": [99, 80],
                  "overview": "The hosts take their podcast on tour."}}
    w.run(DOC_AUTO_SERVICES="", today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1")
    assert w.ids("4") == []                          # not named after anyone in it; podcast shows never


def test_a_release_out_earlier_in_another_country_goes_by_that_date(w):
    w.joblo["2026-12"] = [(d(16), "Spider-Man: Brand New Day 4K"), (d(16), "Other Film 4K")]
    w.tmdb_db = {"Spider-Man: Brand New Day": movie("ttS"), "Other Film": movie("ttO")}
    w.world = {"UK": [("Spider-Man: Brand New Day 4K", "2026", "2026-12-14")]}
    w.run(today="2026-12-08")                     # the window runs to Dec 14: the UK date brings it in
    assert w.ids("1") == ["ttS"]


def test_a_source_blocked_for_good_is_a_quiet_note_not_an_alert(w):
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"Alien": movie("tt1")}
    for day in ("2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"):
        w.run(today=day)
    assert "releases.com has given no releases" not in (w.tmp / "attention.md").read_text()
    assert "releases.com has given no releases" in w.summary


def test_past_months_are_read_once_a_week_and_their_titles_kept_in_between(w):
    w.joblo["2026-06"] = [(dt.date(2026, 6, 9), "June Film (4K)")]
    w.joblo["2026-12"] = [(d(1), "Alien (4K)")]
    w.tmdb_db = {"June Film": movie("tt6"), "Alien": movie("tt1")}
    w.run(today="2026-12-08")                         # first run: every month read
    asked = []
    real = w.joblo
    w.run_hook = lambda s: w.mp.setattr(s, "scrape_month",
                                        lambda y, u: asked.append(u.split("new-movies/")[1][:7])
                                        or real.get(u.split("new-movies/")[1][:7].replace("/", "-"), []))
    w.run(today="2026-12-09")                         # next night: only the recent weeks and ahead
    assert sorted(set(asked)) == ["2026/11", "2026/12"]
    assert sorted(w.ids("1")) == ["tt1", "tt6"]       # June's title kept from the saved read
    asked.clear()
    w.run(today="2026-12-15")                         # a week on: every month again
    assert "2026/06" in asked and sorted(w.ids("1")) == ["tt1", "tt6"]


def test_vod_a_title_many_people_wait_for_on_trakt_goes_in_without_a_known_lead(w):
    w.have.add("4")
    w.tv = {"1": {"name": "Big New Network Drama", "seasons": [(1, "2026-12-08")], "network": "NBC"},   # 1,376
            "2": {"name": "Small New Network Drama", "seasons": [(1, "2026-12-08")], "network": "NBC"},  # 40
            "3": {"name": "Old Network Drama", "seasons": [(1, "2026-11-20")], "network": "NBC"}}      # too late
    w.vod = {"tt1100": vod("Awaited Tubi Film", "2026-12-08", votes=0, cinema=False, on="Tubi", cast=["Nobody"]),
             "tt1101": vod("Indie Rent Film", "2026-12-08", votes=20, cinema=False),            # 600: in (500+)
             "tt1102": vod("Cheap Rent Film", "2026-12-08", votes=20, cinema=False)}            # 400: out
    w.trakt = {"tt91": 1376, "tt92": 40, "tt93": 5000, "tt1100": 900, "tt1101": 600, "tt1102": 400}
    w.run(today="2026-12-08", VOD_ONLY="1", VOD_LIVE="1", VOD_TV="1", TRAKT_CLIENT_ID="x")
    assert sorted(w.ids("4")) == ["tt1100", "tt1101", "tt91"]
    assert "tt93" not in w.trakt_asked                 # out for weeks already: never looked at (no late entry)
