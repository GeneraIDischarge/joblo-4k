![Latest 4K Blu-ray Releases](assets/banner.png)

# JoBlo 4K → MDBList

Keeps four [MDBList](https://mdblist.com) lists up to date by itself, every night. Use them in any app that reads MDBList (Stremio, Kodi, Plex tools, Radarr/Sonarr and so on).

Newest release is always at the top. All dates are US release dates. Nothing needs changing for a new month or a new year.

---

## The lists

| List | What's in it | How long titles stay |
|---|---|---|
| **Latest 4K Blu-ray Releases** | Films and shows out on 4K for the **first time**, from the last 12 months up to a week ahead | Until they're older than 12 months, then they move to the all-time list |
| **Latest Blu-ray Releases (No 4K)** | Popular titles that only got a regular Blu-ray, from January 2026 on | Until the title comes out on 4K, then it moves to a 4K list |
| **All 4K Blu-ray Releases (2016-)** | Every 4K release from **before** the 12-month window, back to 2016 | For good |
| **Latest VOD Releases** *(preview only for now)* | Films out to watch at home for the **first time**, anywhere, on any service (streaming, rent or buy), from the last 30 days. English only, no anime, new films only, 300+ TMDB votes. Sources: TMDB's digital release dates (every country), with blu-ray.com's digital calendar as backup (not JoBlo) | 30 days after their first VOD date |

A title is never in both 4K lists at once.

---

## What gets in

**Everyone (all lists):**
- English-language only.
- Popular enough on TMDB:

  | Title | Votes needed |
  |---|---|
  | New film (made the year of its disc release, or the year before) | **300+** |
  | Older film | **600+** |
  | TV show on the Blu-ray list | **600+** |

  "New" is judged by the release date, so nothing drops out on New Year's Day.
- No anime.
- Your **manual adds** skip every rule.

**Latest 4K lists first-time 4K releases only.**
- A film already on 4K that comes out on 4K **again** (a re-release, Steelbook, limited, collector's or anniversary edition, or a box set) is left out, and stays at its first 4K date.
- **Except a Dolby Vision upgrade:** if blu-ray.com's specs show the new disc has **Dolby Vision** and every earlier 4K disc of the film was HDR10 only, it's a real upgrade. If either disc's specs aren't posted yet, it's checked again each night.
- **Or a new 4K restoration:** the film's own announcement on physicalmedia.news must say the disc has a **new** 4K restoration or master. Every check must pass: the headline names the film and is about a 4K disc, the article gives the film's year and was written within a year of the release, the wording is "new 4K restoration / new 4K master / newly restored in 4K" (a 1080p disc "from a 4K scan" doesn't count), and nothing says it's the restoration already out ("already has the restoration", "same master as"). Until an article is found, it's checked again each night, for up to a month after release.
- Either kind of upgrade goes in **a week after its release date**, at its release date, and the Summary marks it as a re-release and says why.
- Any other real upgrade: add it yourself under `manual_adds` in `fixes.json` and it goes in at its date.
- TV shows (a new season is new) and manual adds are always listed.

**Other details:**
- **Box sets** are split into their films. Titles joined by " / " count as a box set too.
- **TV seasons** are added as the whole show.
- **Years are trusted:** a TMDB match more than 2 years from the source's year is refused, so *Frankenstein (1981)* can never become *Young Frankenstein*.
- **No duplicates:** if two sources list the same title, the higher one in the order below wins.

---

## Where the releases come from

1. **JoBlo**, the main source. Every month is always tried. JoBlo sometimes refuses GitHub. A refused month is tried again a few seconds later, then once more at the end of the run. Its block is never worked around.
2. **Backups**, in this order:
   - physicalmedia.news
   - blu-ray.com
   - releases.com (exact dates only)
   - HD Report

   They fill in anything JoBlo missed or couldn't be read for, under the same rules.

If a site is down, the titles it gave last time are kept. A release that's already out is remembered, so a half-loaded page can't drop it.

**4K memory:** every title any source has ever listed on 4K is remembered, back to 2016. Those titles never go in the Blu-ray (No 4K) list.

---

## What happens each night (00:17 UTC)

1. **Tests** run first. If any fail, the lists aren't touched.
2. The sources are read and every title is matched on TMDB.
3. The lists on MDBList are updated, **only if something changed**. A quiet day uses no MDBList calls. A list that changes is rebuilt in order (MDBList adds new titles at the bottom), which takes a few dozen calls.
4. A report is written on the run's **Summary** page.
5. What was learned is saved in `cache.json`, so later runs are quick.

**Extra jobs:**
- **Weekly:** each list is checked against mdblist.com and repaired if it was emptied or edited by hand.
- **First run of each month:** the all-time list is rebuilt, newest first. That takes about 130 calls; new titles go at the bottom on other days.
- **MDBList daily limit:** if a run hits it, progress is saved and the next run carries on.

00:17 UTC is just after the MDBList limit resets at UK midnight, so every run starts with a full allowance.

---

## Setup

1. On mdblist.com, create four **static** lists with exactly these names:
   - `Latest 4K Blu-ray Releases`
   - `Latest Blu-ray Releases (No 4K)`
   - `All 4K Blu-ray Releases (2016-)`
   - `Latest VOD Releases` (optional: until it exists the run just skips it)
2. In GitHub, go to **Settings → Secrets and variables → Actions** and add two secrets:
   - `TMDB_API_KEY`
   - `MDBLIST_API_KEY`

   Keys go here only, never in the code or a chat.
3. Go to **Actions → Update MDBList → Run workflow** for the first run. After that it runs every night by itself.

---

## Fixing titles and adding your own

Everything you'd edit is in **`fixes.json`**. You never need to touch the script.

- **`fixes`**: corrects a title the script gets wrong. Give a better search with a year, an exact IMDb id, the films in a box set, or `{"skip": true}`. The `_help` section shows each form.
- **`manual_adds`**: always adds a title, e.g.
  ```json
  {"date": "2026-12-08", "title": "Jerry Maguire (1996)"}
  ```

A mistake in the file (a missing comma, say) doesn't break anything. The last good version is used and the Summary tells you what's wrong.

---

## Trying changes safely: the Simulation

**Actions → Simulation → Run workflow** does a full run but **never touches MDBList**. Its Summary shows exactly what each list would hold, and what was left out and why.

- Its report starts with **Coming up**: every release that qualifies over the next 30 days, with dates. These are only shown; each is added to your lists a week before its release, as usual.
- Tick **use TMDB** for an exact preview.
- Tick **fresh** to start from nothing, like a first run.
- Type a date in **today** (e.g. `2026-12-20`) to preview a coming week.

---

## When something goes wrong

- **Where to look:** **Actions → the run → Summary**. It shows every title added or removed and why, notes, and the full lists.
- **Alerts:** if something needs you, a GitHub issue called **"MDBList update needs attention"** opens. It closes itself once things are fine.

| You see | What it means / what to do |
|---|---|
| `UNMATCHED: 'Some Title'` | TMDB couldn't find it. Add it to `fixes.json`. |
| `TYPO FIXED: 'Title' -> Other` | A typo was fixed. If it picked the wrong film, add a fix. |
| `BOX SET needs adding to fixes.json` | List the set's films in `fixes.json`. |
| `TMDB failed for N titles` | TMDB down or `TMDB_API_KEY` wrong. Lists left as they are; next run retries. |
| `would drop from N to M titles` | Probably a source failing, so the list was left alone. If the drop is real: **Run workflow** with **Let a list shrink by more than half** ticked. |
| JoBlo unreadable for 14 days | A few blocked days are normal. This only alerts after two weeks straight. |
| A backup site gives nothing 3 runs in a row | Its page probably changed. The other sources cover meanwhile. |
| Daily API limit hit | Nothing to do. The next run carries on. |

For the full history of decisions and what a normal run looks like, see **`HANDOVER.md`**.

---

## Files

| File | What it is |
|---|---|
| `scrape_to_mdblist.py` | The main script |
| `fixes.json` | Your fixes and manual adds |
| `cache.json` | The script's memory (made by the script; safe to delete, everything is rebuilt) |
| `HANDOVER.md` | Every decision, what to expect, where to look if it fails |
| `tests/` | Offline tests with fake versions of every site |
| `simulate.py` | The Simulation |
| `source_test.py` | Checks which release sites GitHub can reach. Changes nothing |
| `requirements.txt` | Python packages, with pinned versions |
| `.github/workflows/` | `update.yml` (nightly), `simulation.yml`, `tests.yml`, `source-test.yml` |

---

## Settings (optional)

Add any of these under `env:` in `.github/workflows/update.yml` to change the default.

**List names and IDs**

| Setting | Default |
|---|---|
| `MDBLIST_LIST_NAME` | `Latest 4K Blu-ray Releases` |
| `MDBLIST_BD_LIST_NAME` | `Latest Blu-ray Releases (No 4K)` |
| `MDBLIST_ARCHIVE_LIST_NAME` | `All 4K Blu-ray Releases (2016-)` |
| `MDBLIST_LIST_ID`, `MDBLIST_BD_LIST_ID`, `MDBLIST_ARCHIVE_LIST_ID` | none: use a list ID instead of the name |

**What goes in**

| Setting | Default | Meaning |
|---|---|---|
| `MONTHS_BACK` | `12` | Months the Latest lists cover |
| `START_MONTH` | none | A fixed start month (e.g. `2026-01`) instead of the rolling 12 months |
| `LOOKAHEAD_DAYS` | `7` | Days ahead to include, counting today |
| `NEW_4K_MIN_VOTES` | `300` | Votes for a new 4K film |
| `EXTRA_MIN_VOTES` | `1000` | Votes for an older 4K title (600 with the grace) |
| `BD_MOVIE_MIN_VOTES` | `300` | Votes for a new movie on the Blu-ray list |
| `BD_OLD_MOVIE_MIN_VOTES` | `1000` | Votes for an older movie on the Blu-ray list (600 with the grace) |
| `BD_SHOW_MIN_VOTES` | `1000` | Votes for a TV show on the Blu-ray list (600 with the grace) |
| `VOTE_GRACE` | `400` | Lowers the three 1000 bars by this much. `0` for a strict 1000 |
| `ENGLISH_ONLY` | `1` | `0` allows any language |
| `FIRST_4K_ONLY` | `1` | `0` lists every 4K re-issue, Steelbooks and box sets too |
| `DV_UPGRADES` | `1` | `0` leaves out Dolby Vision upgrades too |
| `RESTORATION_UPGRADES` | `1` | `0` leaves out re-releases on a new 4K restoration |
| `DV_WAIT_DAYS` | `7` | Days after its release an upgraded re-release goes in |
| `DV_MAX_PAGES` | `300` | Pages read per run at most for the upgrade checks (blu-ray.com disc pages, physicalmedia.news searches) |
| `NEW_EDITIONS` | `0` | `1` also lists plain new 4K releases of films already on 4K (not Steelbooks or box sets) |
| `REISSUE_GRACE_DAYS` | `60` | Two 4K dates of a film this close count as one release (sites' dates differ) |
| `YEAR_SLACK` | `2` | How far a TMDB match's year may be from the source's year |
| `BD_KEEP` | `1` | `0` drops Blu-ray titles after 12 months instead of keeping them until 4K |
| `FUZZY_MIN` | `0.85` | How close (0–1) a title must be for a typo fix |

**Safety and limits**

| Setting | Default | Meaning |
|---|---|---|
| `MAX_SHRINK` | `0.5` | A list losing more than this share in one run is left alone |
| `MAX_TMDB_ERRORS` | `10` | More TMDB failures than this and the lists are left alone |
| `LIST_CHECK_DAYS` | `7` | How often the real lists are checked |
| `JOBLO_ALERT_DAYS` | `14` | Days JoBlo can be unreadable before an alert |
| `SOURCE_ALERT_RUNS` | `3` | Empty runs from a backup site before an alert |
| `ADD_BATCH` | `100` | Titles per MDBList call |
| `TMDB_WORKERS` | `8` | TMDB lookups done at the same time |
| `ADD_DELAY` | `1.1` | Seconds between MDBList calls |
