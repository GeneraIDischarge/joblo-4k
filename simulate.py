"""Simulation: a full run of the daily update that never touches MDBList.

- JoBlo, blu-ray.com, HD Report and releases.com are read for real, with fixes.json and the same rules.
- MDBList is replaced by stand-in lists, so your real lists and your daily API limit are untouched.
- TMDB is simulated too, unless SIM_REAL_TMDB=1 and TMDB_API_KEY are given (read-only, no daily limit):
  simulated TMDB counts every title as found and popular, so you see every candidate the sources give;
  real TMDB gives an exact preview, with obscure titles filtered out as in the real run.
- Nothing is saved or committed. At the end every title in each list, and every title left out, is shown.
"""
import io
import os
import re
import sys
import contextlib
import json
import shutil
import tempfile

REAL_TMDB = os.environ.get("SIM_REAL_TMDB") == "1" and bool(os.environ.get("TMDB_API_KEY"))


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def fake_tmdb(path, **params):
    """Stand-in TMDB: every search finds exactly what was searched, as a popular English title."""
    q = params.get("query", "")
    if path in ("search/movie", "search/tv"):
        if not q:
            return {"results": []}
        kind = path.split("/")[1]
        year = params.get("year") or params.get("first_air_date_year") or ""
        day = f"{year}-01-01" if year else ""
        hit = {"id": f"{kind}-{slug(q)}", "vote_count": 999999, "original_language": "en", "genre_ids": []}
        hit.update({"name": q, "first_air_date": day} if kind == "tv" else {"title": q, "release_date": day})
        return {"results": [hit]}
    if path.endswith("/external_ids"):
        return {"imdb_id": "sim:" + path.split("/")[1]}
    return {"results": []}       # collections, release dates: nothing known


def read_json(path):
    with open(path) as f:
        return json.load(f)


KEEP_KEYS = ("__4k_known__", "__4k_discs__", "__4k_discs__done", "__dolby_vision__", "__new_restoration__")   # memories a Simulation reuses


def simulate(out_path="simulation.md"):
    work = tempfile.mkdtemp(prefix="simulation-")
    here = os.path.dirname(os.path.abspath(__file__))
    fresh = os.environ.get("SIM_FRESH") == "1"           # start from nothing: the real cache.json is not used
    for name in ("fixes.json",) if fresh else ("fixes.json", "cache.json"):   # a copy: the real files never change
        if os.path.exists(os.path.join(here, name)):
            shutil.copy(os.path.join(here, name), work)
    # with real TMDB, reuse the lookups the last Simulation made (kept by the workflow; reset when the
    # script or fixes.json change). Your real cache.json, if there is one, always comes first.
    lookups = os.environ.get("SIM_LOOKUPS") if REAL_TMDB else None
    if lookups and os.path.exists(lookups):
        cache_path = os.path.join(work, "cache.json")
        cache = read_json(cache_path) if os.path.exists(cache_path) else {}
        try:
            saved = read_json(lookups)
        except ValueError:
            saved = {}
        added = 0
        for k, v in saved.items():
            if (not k.startswith("__") or k in KEEP_KEYS) and k not in cache:
                cache[k] = v
                added += 1
        with open(cache_path, "w") as f:
            json.dump(cache, f)
        print(f"Reusing {added} TMDB lookups from the last Simulation")
    os.chdir(work)
    os.environ.setdefault("TMDB_API_KEY", "simulated")
    os.environ["MDBLIST_API_KEY"] = "simulated"
    os.environ["ADD_DELAY"] = "0"
    os.environ["VOD_LIVE"] = "1"          # the VOD list is preview-only: the Simulation (stand-in MDBList) shows it
    os.environ["ATTENTION_FILE"] = os.path.join(work, "attention.md")
    summary_file = os.environ.pop("GITHUB_STEP_SUMMARY", None)   # we write our own, fuller page
    # the sources are read a month ahead, so the report can show what's coming; the lists still only get what the
    # real run would add (today and the next LOOKAHEAD_DAYS - 1 days)
    ahead = int(os.environ.get("LOOKAHEAD_DAYS") or 2)
    upcoming_days = int(os.environ.get("SIM_UPCOMING_DAYS") or 30)
    sys.path.insert(0, here)
    import scrape_to_mdblist as s
    import datetime as dt
    today = dt.date.fromisoformat(os.environ["TODAY"]) if os.environ.get("TODAY") else dt.date.today()
    last_day = (today + dt.timedelta(days=ahead - 1)).isoformat()
    upcoming = {}

    if not REAL_TMDB:
        s.tmdb = fake_tmdb

    # stand-in MDBList: both lists exist and start empty; every call is counted
    real_get, real_post = s.requests.get, s.requests.post
    def real_lists(saved):
        """The stand-in lists start as your real ones (what cache.json says is in them), so the preview shows
        only real changes and the true number of calls. With no cache.json (fresh), they start empty."""
        return {lid: [(e["type"], e["imdb"]) for e in saved.get(key, []) if isinstance(e, dict)]
                for lid, key in (("1", s.SYNCED), ("2", s.SYNCED_BD), ("3", s.SYNCED_ARCHIVE), ("4", s.SYNCED_VOD))}

    start_cache = os.path.join(work, "cache.json")
    lists = real_lists(read_json(start_cache) if os.path.exists(start_cache) else {})
    names = {"1": s.LIST_NAME, "2": s.BD_LIST_NAME, "3": s.ARCHIVE_LIST_NAME, "4": s.VOD_LIST_NAME}
    calls = {"n": 0}

    class Resp:
        def __init__(self, body):
            self.status_code, self._b, self.text = 200, body, "ok (simulated)"

        def json(self):
            return self._b

        def raise_for_status(self):
            pass

    def get(url, *a, **k):
        if not url.startswith(s.MDB):
            return real_get(url, *a, **k)
        calls["n"] += 1
        if url.endswith("/lists/user"):
            return Resp([{"id": int(i), "name": n} for i, n in names.items()])
        items = lists[url.split("/lists/")[1].split("/")[0]]
        return Resp({"movies": [{"imdb_id": x} for t, x in items if t == "movie"],
                     "shows": [{"imdb_id": x} for t, x in items if t == "show"]})

    def post(url, *a, json=None, **k):
        if not url.startswith(s.MDB):
            return real_post(url, *a, json=json, **k)
        calls["n"] += 1
        lid = url.split("/lists/")[1].split("/")[0]
        items = [("movie", m["imdb"]) for m in json["movies"]] + [("show", m["imdb"]) for m in json["shows"]]
        if url.endswith("/add"):
            lists[lid] += [x for x in items if x not in lists[lid]]
        else:
            lists[lid] = [x for x in lists[lid] if x not in items]
        return Resp({"ok": True})

    s.requests.get, s.requests.post = get, post

    # remember the full list each sync is asked to build (with titles and dates)
    wanted = {}
    real_sync = s.sync_list

    ahead_pass = [False]

    def sync(cache, today, label, name, fixed_id, desired, key, required):
        if ahead_pass[0]:                                   # the month-ahead pass: only "Coming up" is kept
            upcoming[label] = [e for e in desired if e["date"] > last_day]
        else:
            wanted[label] = list(desired)
        return real_sync(cache, today, label, name, fixed_id, desired, key, required)

    s.sync_list = sync
    real_archive = s.sync_archive

    def archive(cache, today, name, fixed_id, desired, latest=()):
        if not ahead_pass[0]:
            wanted["All-time 4K (2016-)"] = list(desired)
        return real_archive(cache, today, name, fixed_id, desired, latest)

    s.sync_archive = archive

    # pages are read once: the second pass gets exactly what the first one read (no extra requests to any site)
    real_fetch, pages = s.fetch, {}

    def fetch(url, headers=None, timeout=60):
        if not ahead_pass[0] and url in pages:
            return pages[url]
        pages[url] = real_fetch(url, headers, timeout)
        return pages[url]

    s.fetch = fetch
    real_scrape = s.scrape_month
    months_read = {}

    def scrape_month(year, url):
        if not ahead_pass[0] and url in months_read:
            return months_read[url]
        months_read[url] = real_scrape(year, url)
        return months_read[url]

    s.scrape_month = scrape_month

    # 1) a month ahead, only for the "Coming up" list. 2) the real run's window, for the lists themselves.
    cache_file = os.path.join(work, "cache.json")
    before = read_json(cache_file) if os.path.exists(cache_file) else {}
    print(f"Reading {upcoming_days} days ahead for the Coming up list (quietly)...")
    ahead_pass[0], s.LOOKAHEAD_DAYS = True, max(ahead, upcoming_days + 1)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            s.main()
    except SystemExit:
        pass
    except Exception as e:                                  # the lists below don't depend on it
        print("  the month-ahead pass failed:", e)
    # Dolby Vision re-releases wait a week after release: the month-ahead pass knows when each one goes in
    waiting = [(t, why.split("goes in on ")[1][:10], why.split(";")[0]) for t, why in s.REPORT.get("upgrade", [])
               if "goes in on " in why]
    learned = s.load(cache_file, {})                        # keep its TMDB lookups, forget everything else
    # the discs coming up that won't go in (the real run's pass forgets titles outside its window, so taken here)
    in_month = lambda day: today.isoformat() < (day or "") <= (today + dt.timedelta(days=upcoming_days)).isoformat()
    soon_discs = [(v.get("votes") or 0, v.get("date"), k, v.get("unused")) for k, v in learned.items()
                  if not k.startswith("__") and isinstance(v, dict) and v.get("unused") and in_month(v.get("date"))]
    for t, why in s.REPORT.get("joblo_out", []):
        v = learned.get(t)
        if isinstance(v, dict) and in_month(v.get("date")):
            soon_discs.append((v.get("votes") or 0, v.get("date"), t, f"JoBlo title, {why}"))
    for t, n, need in s.REPORT.get("low", []):
        v = learned.get(t)
        if isinstance(v, dict) and in_month(v.get("date")):
            soon_discs.append((n, v.get("date"), t, f"not popular ({n:,} votes, needs {need:,})"))
    before.update({k: v for k, v in learned.items() if not k.startswith("__") or k in KEEP_KEYS})
    with open(cache_file, "w") as f:
        json.dump(before, f)
    lists.update(real_lists(before))
    calls["n"] = 0
    s.REPORT.clear()
    s.REPORT.update({"attention": [], "notes": []})
    ahead_pass[0], s.LOOKAHEAD_DAYS = False, ahead

    exit_msg = None
    try:
        s.main()
    except SystemExit as e:
        exit_msg = str(e)

    # ---- the report
    cache = s.load(os.path.join(work, "cache.json"), {})
    if lookups:
        with open(lookups, "w") as f:
            json.dump({k: v for k, v in cache.items() if not k.startswith("__") or k in KEEP_KEYS}, f)
    out = ["# Simulation", "",
           "A full run of the daily update. **MDBList was never contacted** (stand-in lists were used), "
           "and nothing was saved.", "",
           ("**TMDB: real** (read-only), so this is an exact preview of your lists."
            if REAL_TMDB else
            "**TMDB: simulated**, so every title counts as found and popular. This shows **every candidate** "
            "the sources gave; the real run will drop obscure titles. Turn on *use the TMDB key* for an exact preview."),
           ""]
    if exit_msg:
        out += [f"**The run stopped:** {exit_msg}", ""]
    out.append(f"Simulated MDBList calls this run would use: **{calls['n']}**.")
    out.append("")
    end = (today + dt.timedelta(days=upcoming_days)).isoformat()
    soon = sorted(((e, label) for label, rows in upcoming.items() for e in rows if e["date"] <= end),
                  key=lambda x: (x[0]["date"], x[1]))
    out += [f"## Coming up — {len(soon)} titles from {(today + dt.timedelta(days=ahead)).isoformat()} to {end}", "",
            "Not in the lists yet: each disc is added the day before its release date (in a world-first country, the day before that). Sources often add or move "
            "titles, so this can change.", "", "| Date | Title | List | Source | TMDB votes |", "|---|---|---|---|---|"]
    soon_dv = sorted((day, t, why) for t, day, why in waiting if last_day < day <= end)
    for e, label in soon:
        src = e["title"].split("]")[0][1:] if e["title"].startswith("[") else "JoBlo / your fixes"
        name = e["title"].split("] ", 1)[1] if e["title"].startswith("[") else e["title"]
        name += f" — *{e['upgrade']}*" if e.get("upgrade") else ""
        out.append(f"| {dt.date.fromisoformat(e['date']).strftime('%a %b %d')} | {name.replace('|', '/')} | {label} | "
                   f"{src} | {s.votes_txt(e)} |")
    if soon_dv:
        out += ["", "Upgraded re-releases (films already on 4K whose new disc adds Dolby Vision or has a new 4K "
                "restoration) go in a week after their release:", "", "| Goes in | Title | Why |", "|---|---|---|"]
        out += [f"| {dt.date.fromisoformat(day).strftime('%a %b %d')} | {t.split('] ', 1)[-1].replace('|', '/')} | {why} |"
                for day, t, why in soon_dv]
    out.append("")
    for label, rows in wanted.items():
        out += [f"## {label} list — {len(rows)} titles", "", f"| # | Date | Title | Source | {'IMDb' if label == 'VOD' else 'TMDB'} votes | IMDb |", "|---|---|---|---|---|---|"]
        for n, e in enumerate(rows, 1):
            src = e["title"].split("]")[0][1:] if e["title"].startswith("[") else "JoBlo / your fixes"
            name = e["title"].split("] ", 1)[1] if e["title"].startswith("[") else e["title"]
            imdb = e["imdb"] if e["imdb"].startswith("sim:") else f"[{e['imdb']}](https://www.imdb.com/title/{e['imdb']}/)"
            name += f" — *{e['upgrade']}*" if e.get("upgrade") else ""
            if label == "VOD":
                src = e.get("where") or "?"
            out.append(f"| {n} | {e['date']} | {name.replace('|', '/')} | {src} | {s.votes_txt(e)} | {imdb} |")
        out.append("")
    vod_out = s.REPORT.get("vod_out", [])
    if "VOD" in wanted or vod_out:
        out += [f"## VOD: every film checked and left out — {len(vod_out)}", "",
                "The VOD list is the first time a film can be watched at home, anywhere, on any service (streaming, "
                f"rent or buy), in the last {s.VOD_DAYS} days; English-language films only. Its date is the earliest TMDB "
                f"(any country) or a release-date site gives. Popularity: {s.VOD_IMDB_MIN_VOTES:,}+ IMDb votes. "
                "Preview only: the nightly run doesn't touch it yet.", "",
                "| First at home | Film | IMDb votes | Why left out |", "|---|---|---|---|"]
        out += [f"| {day or '?'} | {t.replace('|', '/')} | {v:,} | {why} |" for day, t, v, why in vod_out]
        out.append("")
    soon_vod = sorted(set(s.REPORT.get("vod_upcoming_out", [])), key=lambda x: (-x[2], x[0]))
    if soon_vod:
        out += [f"## VOD: coming up but won't go in — {len(soon_vod)} (most IMDb votes first)", "",
                "| IMDb votes | Date | Title | Why |", "|---|---|---|---|"]
        out += [f"| {v:,} | {day} | {t.replace('|', '/')} | {why} |" for day, t, v, why in soon_vod]
        out.append("")
    ups = s.REPORT.get("upgrade", [])
    out += [f"## Re-releases listed as real upgrades — {len(ups)}", "",
            "A film already on 4K whose new disc adds Dolby Vision (blu-ray.com's specs; every earlier 4K disc "
            "of it was HDR10 only), or whose announcement on physicalmedia.news says it has a NEW 4K restoration.", ""] + [f"- {t} — {why}" for t, why in ups] + [""]
    left = [(v.get("unused"), k) for k, v in cache.items()
            if not k.startswith("__") and isinstance(v, dict) and v.get("unused")]
    left += [(f"not popular ({n} votes, needs {need})", t) for t, n, need in s.REPORT.get("low", [])]
    left += [(f"re-issue: first on 4K {first}", t) for t, first in s.REPORT.get("reissue", [])]
    left += [(f"JoBlo title, {why}", t) for t, why in s.REPORT.get("joblo_out", [])]
    left = sorted(left, key=lambda x: (x[0], x[1]))
    # the discs coming up that won't go in, most popular first (the month-ahead pass saved each one's date)
    soon = sorted(set(soon_discs), key=lambda x: (-x[0], x[1] or ""))
    soon.sort(key=lambda x: (-x[0], x[1]))
    out += [f"## Discs coming in the next {upcoming_days} days that won't go in — {len(soon)} (most votes first)", "",
            "| Votes | Date | Title | Why |", "|---|---|---|---|"]
    out += [f"| {n:,} | {d} | {t.replace('|', '/')} | {r} |" for n, d, t, r in soon]
    out.append("")
    out += [f"## Left out — {len(left)} titles", "", "| Reason | Title |", "|---|---|"]
    out += [f"| {r} | {t.replace('|', '/')} |" for r, t in left]
    out.append("")
    attention = s.REPORT["attention"]
    if attention:
        out += ["## Would need attention", ""] + [f"- {x}" for x in dict.fromkeys(attention)] + [""]
    text = "\n".join(out)
    with open(os.path.join(here, out_path) if not os.path.isabs(out_path) else out_path, "w", encoding="utf-8") as f:
        f.write(text)
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return wanted, left, exit_msg


VOD_SERVICES_SHOWN = [("Sky Go", 29), ("NOW", 39), ("AMC+", 526), ("The Roku Channel", 207), ("Shudder", 99),
                      ("MUBI", 11), ("Starz", 43), ("Tubi", 73)]


def vod_by_service(s, want, vod_out, start, last):
    """Every film first out at home in the window that TMDB says is on each of these services (US or UK), its
    production companies, and whether it's in the list or why not."""
    inn = {e["title"] for e in want}
    why = {t: w for d, t, v, w in vod_out}
    out = ["", "## Films on each smaller service (US/UK, first out at home in the window)", "",
           "Production companies decide if it's the service's own film; otherwise it's an ordinary film.", ""]
    for name, pid in VOD_SERVICES_SHOWN:
        ids = []
        for region in ("US", "GB"):
            for page in range(1, 6):
                data = s.tmdb("discover/movie", page=page, with_release_type=4, **{
                    "release_date.gte": start.isoformat(), "release_date.lte": last.isoformat(),
                    "watch_region": region, "with_watch_providers": str(pid),
                    "with_watch_monetization_types": "flatrate|free|ads", "sort_by": "primary_release_date.desc"})
                ids += [r["id"] for r in data.get("results") or [] if r["id"] not in ids]
                if page >= (data.get("total_pages") or 1):
                    break
        out += [f"### {name} — {len(ids)} films", ""]
        if not ids:
            out += ["(none)", ""]
            continue
        out += ["| Film | Language | Made by | TMDB votes | In the list? |", "|---|---|---|---|---|"]
        for mid in ids:
            f = s.tmdb(f"movie/{mid}", append_to_response="external_ids") or {}
            year = (f.get("release_date") or "")[:4]
            title = f"{f.get('title') or mid} ({year})" if year else str(f.get("title") or mid)
            made = ", ".join(c.get("name", "") for c in (f.get("production_companies") or [])[:3]) or "?"
            status = "**yes**" if title in inn else why.get(title, "not checked (no first home date in the window)")
            out.append(f"| {title.replace('|', '/')} | {f.get('original_language') or '?'} | {made.replace('|', '/')} | "
                       f"{f.get("vote_count", 0)} | {status} |")
        out.append("")
    return out


def services_year():
    """The past 365 days, smaller services only: how many English films each had, how many were its OWN films
    (the VOD rules' test), and how many of those would pass 5,000+ IMDb votes and a 7.0+ rating."""
    import datetime as dt
    if not REAL_TMDB:
        sys.exit("Needs the TMDB key: tick 'use TMDB' too.")
    os.environ.setdefault("MDBLIST_API_KEY", "simulated")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import scrape_to_mdblist as s
    today = dt.date.fromisoformat(os.environ["TODAY"]) if os.environ.get("TODAY") else dt.date.today()
    start = today - dt.timedelta(days=365)
    rows, own_rows = [], []
    for name, pid in VOD_SERVICES_SHOWN:
        ids, capped = [], False
        for region in ("US", "GB"):
            page = 1
            while True:
                data = s.tmdb("discover/movie", page=page, with_release_type=4, with_original_language="en", **{
                    "release_date.gte": start.isoformat(), "release_date.lte": today.isoformat(),
                    "watch_region": region, "with_watch_providers": str(pid),
                    "with_watch_monetization_types": "flatrate|free|ads", "sort_by": "primary_release_date.desc"})
                ids += [r["id"] for r in data.get("results") or [] if r["id"] not in ids]
                if page >= (data.get("total_pages") or 1):
                    break
                if page >= 40:
                    capped = True
                    break
                page += 1
        own = []
        for mid in ids:
            f = s.tmdb(f"movie/{mid}", append_to_response="release_dates,external_ids,keywords") or {}
            day, _ = s.first_digital(f.get("release_dates"))
            if not day or day < start.isoformat():
                continue                                   # first home release before the year: not new
            svc = s.streaming_service(f, day)
            if svc:
                own.append((day, f, svc))
        votes = s.imdb_votes((f.get("external_ids") or {}).get("imdb_id") for _, f, _ in own) if own else {}
        passed = 0
        for day, f, svc in sorted(own, key=lambda x: x[0], reverse=True):
            imdb = (f.get("external_ids") or {}).get("imdb_id")
            v, r = votes.get(imdb, 0), s.IMDB_RATING.get(imdb, 0)
            ok = svc not in s.VOD_SMALL_SERVICES      # a small service's own film without a known lead is left out
            passed += ok
            own_rows.append(f"| {name} | {day} | {(f.get('title') or '?').replace('|', '/')} ({(f.get('release_date') or '')[:4]}) | "
                            f"{svc} | {v:,} | {r:g} | {'**yes**' if ok else 'no'} |")
        rows.append(f"| {name} | {len(ids)}{'+' if capped else ''} | {len(own)} | {passed} |")
    out = ["# Smaller services over a year", "",
           f"English films first out at home **{start}** to **{today}** that TMDB lists on each service (US or UK).", "",
           "| Service | Films on it | Its own films | Would go in |", "|---|---|---|---|"] + rows
    out += ["", "## Its own films", "", "Sky and AMC+ need no votes; the others need "
            "a known lead actor (Tubi 2+ well-known films/shows, the rest 3+), or they're left out.", "",
            "| Service | First at home | Film | Counted as | IMDb votes | IMDb rating | Would go in |",
            "|---|---|---|---|---|---|---|"] + own_rows
    text = "\n".join(out)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


def simulate_vod():
    """VOD only (a few minutes): builds the VOD list with real TMDB and IMDb and shows every film checked.
    Nothing else is read, MDBList is never contacted, nothing is saved."""
    import datetime as dt
    if not REAL_TMDB:
        sys.exit("VOD only needs the TMDB key: tick 'use TMDB' too.")
    os.environ.setdefault("MDBLIST_API_KEY", "simulated")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import scrape_to_mdblist as s
    today = dt.date.fromisoformat(os.environ["TODAY"]) if os.environ.get("TODAY") else dt.date.today()
    want, counts, start = s.vod_wanted(today)
    last = today + dt.timedelta(days=s.VOD_AHEAD_DAYS)
    vod_out = s.REPORT.get("vod_out", [])
    out = ["# VOD simulation", "",
           f"Run as if today is **{today}**: films first out at home from **{start}** to **{last}** (a film goes in the "
           "day before it drops). Anywhere, any service; English-language films only; new films only; "
           f"{s.VOD_IMDB_MIN_VOTES:,}+ IMDb votes, except a major streaming service's own film (no votes needed). "
           "MDBList was never contacted.", "",
           f"## VOD list — {len(want)} films", "", "| # | Date | Film | Kind | Date from | IMDb votes |", "|---|---|---|---|---|---|"]
    out += [f"| {n} | {e['date']} | {e['title'].replace('|', '/')} | {e.get('kind') or '?'} | {e.get('where') or '?'} | {e['votes']:,} |"
            for n, e in enumerate(want, 1)]
    up = s.REPORT.get("vod_upcoming") or []
    for head, pick in (("Cinema → VOD", lambda k: k.startswith("Cinema")), ("Streaming", lambda k: not k.startswith("Cinema"))):
        rows = [x for x in up if pick(x[2])]
        out += ["", f"## Coming in the next {s.VOD_UPCOMING_DAYS} days — {head} ({len(rows)})", "",
                "| Date | Film | Kind | Status |", "|---|---|---|---|"]
        out += [f"| {d} | {t.replace('|', '/')} | {k} | {w} |" for d, t, k, w in rows]
    soon = s.soon_lines("VOD", want, today, start, last)
    out += [""] + soon[next(i for i, x in enumerate(soon) if x.startswith("**Leaving")):]
    out += ["", "## Left out, by reason", ""] + [f"- {n} × {k}" for k, n in sorted(counts.items(), key=lambda x: -x[1])]
    out += ["", f"## Every film left out — {len(vod_out)}", "", "| First at home | Film | IMDb votes | Why |", "|---|---|---|---|"]
    out += [f"| {d or '?'} | {t.replace('|', '/')} | {v:,} | {why} |" for d, t, v, why in vod_out]
    out += vod_by_service(s, want, vod_out, start, last)
    notes = [x for x in s.REPORT["notes"] if "VOD" in x]
    if notes:
        out += ["", "## Notes", ""] + [f"- {x}" for x in dict.fromkeys(notes)]
    text = "\n".join(out)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    if os.environ.get("SIM_SERVICES_YEAR") == "1":
        services_year()
    elif os.environ.get("SIM_VOD_ONLY") == "1":
        simulate_vod()
    else:
        simulate()
