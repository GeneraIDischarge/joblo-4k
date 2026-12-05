![Latest 4K Blu-ray Releases](assets/banner.png)

# JoBlo 4K → MDBList

Automatically keeps two [MDBList](https://mdblist.com) lists, newest release first, for apps that read MDBList (Stremio, Kodi, Plex tools, Radarr/Sonarr and so on):

- **Latest 4K Blu-ray Releases**: the latest 4K Ultra HD Blu-ray releases.
- **Latest Blu-ray Releases (No 4K)**: popular shows and movies that only got a regular Blu-ray (optional). New releases go in at the top; titles **stay** after the 12 months, newest first, until the title comes out on 4K (then it's taken off, and shows in a 4K list instead). Set `BD_KEEP` to `0` to drop titles after 12 months instead.
- **All 4K Blu-ray Releases (2016-)**: every 4K release from **before** the 12-month window, kept for good (optional). It never overlaps the 4K list: when a title drops off the end of the 4K list, it moves in here. It also holds older 4K releases back to 2016 from blu-ray.com's calendar, under the same rules (English; 300+ TMDB votes for a film that was new when it came out on 4K, 600+ for older ones). JoBlo is only read for the last 12 months. Titles are never removed, except one that is back in the 4K list (a TV show with a new season, say), so the two lists never overlap. If `cache.json` is lost, the list is emptied and refilled in order rather than left with stray titles. Day to day, new titles are added at the bottom (about one MDBList call a day); on the first run of each month the whole list is rebuilt newest 4K release first (about 130 calls, once a month), with titles that no longer qualify kept in their place by date. If the calls run out part way, the next run finishes it.

All dates are US release dates.

It runs on its own every day using GitHub Actions. Nothing needs to be changed for a new month or a new year.

## What ends up in the lists

| What | List | Where it comes from | Rule |
|---|---|---|---|
| 4K Blu-ray releases | 4K | **JoBlo** 4K Blu-ray release pages (main source) | English-language, popular titles: 300+ TMDB votes for new films (made the year of their release or the year before; still collecting votes), 600+ for older ones. Judged by the release date, so nothing drops out on New Year's Day. Your manual adds are never filtered |
| 4K releases JoBlo missed | 4K | In this order: **physicalmedia.news** (main backup; it only shows upcoming releases, so each run remembers what it listed), blu-ray.com release calendar, releases.com 4K calendar (exact days only), HD Report 4K release dates | The same rules as JoBlo: English only, 300+ TMDB votes for new films, 600+ for older ones |
| Regular Blu-rays with **no 4K** | Blu-ray (No 4K) | physicalmedia.news, then the blu-ray.com release calendar | English-language only. TV shows with 600+ votes, new movies (made the year of their release or the year before) with 300+ votes (new films haven't had time to collect many), and older movies with 600+ votes (the 1,000 bars let in titles within 400 of them). Never a title that has a 4K release (see *4K memory* below) |
| Your own additions | 4K | `manual_adds` in `fixes.json` | Always added |

**First-time 4K only:** the Latest 4K list holds films coming to 4K for the **first** time. A new Steelbook, limited, collector's or anniversary edition of a film that was already on 4K is left out (it's in the all-time list at its first 4K date). If a film's first 4K release is inside the 12 months, it's listed at that date even when a later edition comes out. TV shows are exempt (a new season is new), and so are your manual adds. Set `FIRST_4K_ONLY` to `0` to list re-issues too.

- **Time window:** the last 12 months, up to a week ahead (today and the next 6 days). It rolls forward by itself, so the oldest month drops off when a new month starts.
- **Order:** newest release at the top.
- **Box sets** (trilogies, collections and so on) are split into the individual films, newest 4K release first. This works for box sets from every source; from the backup sources only the set's popular films are added. Titles joined by " / " ("Gremlins / Gremlins 2") are a box set too.
- **A title's year is trusted**: if a source gives a film's year, a TMDB match more than 2 years away from it is refused (so "Frankenstein (1981)" can never become Young Frankenstein).
- **TV seasons** are added as the show.
- **4K memory:** the script remembers every film and show any source has ever listed on 4K, including every month of blu-ray.com's calendar back to 2016 (read once, on the first run, which makes that run a few minutes longer). Anything in that memory never goes in the Blu-ray (no 4K) list, and if a 4K version turns up later, the title moves out of it by itself.
- **Anime is skipped.**
- **Nothing is added twice.** If a title comes from more than one source, JoBlo wins, then physicalmedia.news, blu-ray.com, releases.com and HD Report, in that order. A title with a 4K release never goes in the Blu-ray list.

## How it works

1. Reads JoBlo's 4K Blu-ray release pages for each month in the window. JoBlo blocks GitHub's servers directly, so it reads JoBlo through a reader service. JoBlo lets some of those requests through and shows a security check to others, so a refused month gets one more try a few seconds later, and another a few minutes later, after the backup sites have been read. Every month is always tried; a month JoBlo still refuses is covered by the backup sources (and by that month's JoBlo titles saved from an earlier run).
2. Checks physicalmedia.news, blu-ray.com, releases.com and HD Report for popular releases JoBlo missed. JoBlo always stays the main source. releases.com titles listed with only a year, a quarter or "Estimated" are left out. If HD Report starts a new release-dates page (for example for a new year), the script finds it through the site's search.
3. Matches every title to TMDB to get its IMDb ID. A one-word typo is fixed automatically: it only accepts an almost identical title with the same sequel number, from within a year of the given year if one is known. Anything else is corrected in `fixes.json`.
4. Updates the MDBList lists, but only if something changed. A day with nothing new uses **no** MDBList API calls. Once a week it also checks the real lists on MDBList (about 2 calls each) and rebuilds one if it was emptied or edited by hand.
5. Writes a short report on the run's page on GitHub (see below).
6. Runs the offline tests first: if a code change broke something, the lists aren't touched.
7. Saves what it learned in `cache.json`, so later runs are fast and don't look up the same titles again.

### MDBList API limit

MDBList limits API calls per day. The script sends up to 100 titles per call, so rebuilding a list of about 370 titles takes around 11 calls. If the limit is hit anyway, the progress is saved and the next run carries on where it stopped.

If TMDB is down or the TMDB key stops working, the lists are left untouched.

## Setup

1. On mdblist.com, create a **static** list named exactly `Latest 4K Blu-ray Releases`. Only one list should have that name.
   Optionally, also create static lists named exactly `Latest Blu-ray Releases (No 4K)` and `All 4K Blu-ray Releases (2016-)`. If you skip them, the 4K list still works, and the run report reminds you.
2. In the GitHub repository, go to **Settings → Secrets and variables → Actions** and add:
   - `TMDB_API_KEY`: your TMDB API key
   - `MDBLIST_API_KEY`: your MDBList API key
3. Go to **Actions → Update MDBList → Run workflow** to start the first run. After that it runs every day by itself at 00:17 UTC: just after the MDBList daily limit resets at UK midnight (00:17 UK time in winter, 01:17 in summer time), so every run starts with a full allowance.

## Simulation (a safe trial run)

**Actions → Simulation → Run workflow** runs the whole update for real against JoBlo, blu-ray.com, HD Report and releases.com, but **never contacts MDBList**: it uses stand-in lists, so your lists and your daily limit are untouched. Nothing is saved. At the end, the run's **Summary** page lists every title each list would get, in order, plus every title left out and why. It's also kept as a download called `simulation-report`.

- **Default (no keys at all):** TMDB is simulated too, so every title counts as found and popular. You see every candidate the sources give.
- **Tick "use the TMDB key":** an exact preview, with obscure titles filtered out as in the real run. It only reads from TMDB, which has no daily limit.

## Fixing titles and adding releases yourself

Everything you might want to edit is in **`fixes.json`**. You never need to touch the script.

- **`fixes`**: a JoBlo title, exactly as JoBlo shows it, and what it really is. You can give a corrected search with a year, an exact IMDb id, the films in a box set, or `{"skip": true}` to never add it. The file's `_help` section shows each form.
- **`manual_adds`**: releases you want added: `{"date": "2026-12-08", "title": "Jerry Maguire (1996)"}`.

If you make a mistake (a missing comma, say), the run doesn't break. It keeps using the last good version, and the run summary tells you what's wrong. The **Tests** workflow also checks the file whenever you change it.

## Files

| File | What it is |
|---|---|
| `scrape_to_mdblist.py` | The main script |
| `fixes.json` | Your title fixes and manual additions (see above) |
| `tests/` and `.github/workflows/tests.yml` | Offline tests with fake versions of every site. They run on every change and before every daily update. |
| `.github/workflows/update.yml` | Runs the script every day and saves `cache.json` |
| `cache.json` | Created by the script: TMDB matches and what is already in the list. Safe to delete; the next run rebuilds the list from scratch. |
| `source_test.py` and `.github/workflows/source-test.yml` | A manual test that checks which release sites GitHub can reach, including candidate new sources. Changes nothing. |
| `simulate.py` and `.github/workflows/simulation.yml` | The Simulation (see above) |
| `requirements.txt` | Python packages the script needs |
| `HANDOVER.md` | Every decision made, what to expect from a run, and where to look if something goes wrong |

## Settings

These are optional. Add any of them under `env:` in `.github/workflows/update.yml` to change the default.

| Setting | Default | Meaning |
|---|---|---|
| `MDBLIST_LIST_NAME` | `Latest 4K Blu-ray Releases` | Name of the MDBList list to fill |
| `MDBLIST_LIST_ID` | *(none)* | Use this list ID instead of looking the list up by name |
| `MDBLIST_BD_LIST_NAME` | `Latest Blu-ray Releases (No 4K)` | Name of the regular Blu-ray list |
| `MDBLIST_ARCHIVE_LIST_NAME` | `All 4K Blu-ray Releases (2016-)` | Name of the all-time 4K list |
| `MDBLIST_ARCHIVE_LIST_ID` | *(none)* | Use this list ID for the all-time 4K list |
| `MDBLIST_BD_LIST_ID` | *(none)* | Use this list ID for the regular Blu-ray list |
| `LIST_CHECK_DAYS` | `7` | How often (in days) the real lists on MDBList are checked |
| `FUZZY_MIN` | `0.85` | How similar (0 to 1) a title must be for a typo to be fixed automatically |
| `MONTHS_BACK` | `12` | How many months the list covers |
| `START_MONTH` | *(none)* | A fixed start month such as `2026-01`, instead of the rolling window |
| `LOOKAHEAD_DAYS` | `7` | How many days ahead of today to include, counting today |
| `NEW_4K_MIN_VOTES` | `300` | TMDB votes a new 4K film (made the year of its release or the year before) needs (any source) |
| `EXTRA_MIN_VOTES` | `1000` | TMDB votes an older 4K title needs (any source; with `VOTE_GRACE` that's 600+) |
| `ENGLISH_ONLY` | `1` | Backup-source titles must be English-language. Set to `0` to allow any language |
| `BD_SHOW_MIN_VOTES` | `1000` | TMDB votes a TV show on regular Blu-ray needs |
| `BD_MOVIE_MIN_VOTES` | `300` | TMDB votes a new movie on regular Blu-ray needs |
| `BD_OLD_MOVIE_MIN_VOTES` | `1000` | TMDB votes an older movie on regular Blu-ray needs |
| `BD_KEEP` | `1` | The Blu-ray list keeps titles past 12 months until they come out on 4K. `0`: they drop off after 12 months |
| `VOTE_GRACE` | `400` | The three 1000-vote bars above let in titles this close to them, so 600+ gets in. Set `0` for a strict 1000 |
| `MAX_SHRINK` | `0.5` | A list that would lose more than this share of its titles in one run is left alone (a sign a source failed) |
| `MAX_TMDB_ERRORS` | `10` | If more TMDB lookups than this fail in one run, the list is left untouched |
| `ADD_BATCH` | `100` | Titles per MDBList call. Set to `1` for one call per title. |
| `ADD_DELAY` | `1.1` | Seconds to wait between MDBList calls |

## When something needs attention

**Alerts:** when a run finds something that needs you, it opens a GitHub issue called **"MDBList update needs attention"**. You'll get it as a notification (turn on notifications in the GitHub app to see it on your phone). If the problems change, the issue is updated, and you get a comment. Once a run has nothing to report, the issue closes itself.

Every run also writes a short report: open **Actions**, click the run, and read its **Summary**. It shows, for each list, every title **added**, every title **removed and why** (for example *older than the 12-month window*, *no longer listed by its source*, *skipped in fixes.json*, *moved to the 4K list*), and the **full list** (with each title's TMDB votes) in a section you click to open. It also shows anything that **needs attention**, typos that were fixed automatically, and why some backup-source titles weren't added.

GitHub also emails you if a run fails. The full log (**Actions → the run → run**) explains what happened:

- **`UNMATCHED: 'Some Title'`**: TMDB couldn't find a JoBlo title, even with the automatic typo fix. Add it to `fixes.json`. Until then it's checked again every 9 days.
- **`TYPO FIXED: 'Title' -> Other Title`**: a typo was fixed automatically. If it picked the wrong film, add the title to `fixes.json`.
- **`BOX SET needs adding to fixes.json`**: a box set whose films couldn't be worked out automatically. List its films in `fixes.json`.
- **`0 titles` for a month**: that month's JoBlo page couldn't be read this time. The run keeps that month's titles from the last run that read it, if it has any.
- **`TMDB failed for N titles`**: TMDB was down, or the `TMDB_API_KEY` secret is wrong or expired. The list is left untouched, and the next run tries again. If it keeps happening, renew the key.
- **`would drop from N to M titles in one go`**: a source probably failed, so the list was left as it is. If the drop is real, open **Actions → Update MDBList → Run workflow**, tick **Let a list shrink by more than half**, and run it once.
- **`JoBlo hasn't been readable for 14 days in a row`**: JoBlo blocking GitHub on some days is normal (the backups stand in, and it's only a note on the run's Summary). This alert only comes when it has given nothing at all for two weeks straight (`JOBLO_ALERT_DAYS`).
- **`<site> has given no releases for 3 runs in a row`**: one of the backup sites (physicalmedia.news, blu-ray.com, releases.com, HD Report) returned nothing three runs running (`SOURCE_ALERT_RUNS`). Its page has probably changed and its reader needs fixing; the other sources cover meanwhile.
- **Daily API limit exceeded**: nothing to do. The next run carries on where this one stopped.
