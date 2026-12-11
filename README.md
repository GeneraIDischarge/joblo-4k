![Latest 4K Blu-ray Releases](assets/banner.png)

# 4K Blu-ray & VOD release lists for MDBList

Four [MDBList](https://mdblist.com) lists that keep themselves up to date, twice a day, with GitHub Actions. Use them in anything that reads MDBList: Stremio (AIOMetadata and similar addons), Kodi, Plex tools, Radarr/Sonarr and so on.

Newest release always at the top. Nothing needs changing for a new month or a new year.

---

## The lists

| List | What's in it | How long titles stay |
|---|---|---|
| 💿 [**Latest 4K Blu-ray Releases**](https://mdblist.com/lists/generaldischarge/latest-4k-blu-ray-releases) | Films and shows out on 4K disc for the **first time** (plus real upgrades: Dolby Vision or a new 4K restoration), added **the day before** release | 12 months, then they move to the all-time list |
| 📀 [**Latest Blu-ray Releases (No 4K)**](https://mdblist.com/lists/generaldischarge/latest-blu-ray-releases-no-4k) | Popular titles that only got a regular Blu-ray, added the day before release | Until the title comes out on 4K |
| 🗄️ **All 4K Blu-ray Releases (2016-)** | Every first 4K release from before the 12-month window, back to 2016 | For good |
| 📺 [**Latest VOD Releases**](https://mdblist.com/lists/generaldischarge/latest-vod-releases) | Films **and series** out to watch at home for the first time, anywhere in the world, added on the night run of the day they drop (cinema films coming home: the night before) | 30 days |

A title is never in two disc lists at once. Dates are the **earliest official date in any country**.

---

## What gets into the VOD list

Built to be the "what's actually new to watch" list, without the filler most new-release lists are full of.

**Films**
- **Cinema → home:** the first time a cinema film can be watched at home anywhere (digital rent/buy or streaming). Needs **1,000+ IMDb votes by its release day**; votes that come later never count.
- **Streaming originals** made by Netflix, Prime Video, Apple TV+, Disney+, Max, Hulu, Paramount+, Peacock, Sky or BritBox: **day one**, no votes needed.
- **Films a major service only streams** (pickups): day one if a **known actor** leads them. Known means proper roles (top 10 billing, or 3+ episodes of a show) in 3+ well-known titles. Walk-on parts and appearances as themselves don't count.
- **Smaller services** (Tubi, Roku, Shudder, MUBI, Starz...): day one only with a known lead.
- **Major studios' straight-to-VOD films** (DC, Pixar, Marvel...): day one.
- **Non-English films:** a cinema film needs 10,000+ IMDb votes by release day; a streaming film (like *Troll* on Netflix) needs **1,000+ Trakt lists** by release day.
- **Documentaries:** every **Netflix** documentary (film or series, Netflix-made or only streaming there) goes in **on day one** (owner, 10 Dec) if it is on **50+ Trakt lists** by its release day (`NETFLIX_DOC_TRAKT`; owner, 11 Dec: Jean-Michel Basquiat had 33 and was trash; the ones kept had 57–192). On any other service a doc needs **1,000+ Trakt lists** by release day (e.g. *The Murder of JonBenét Ramsey*: 1,404); any other doc you want goes in by `vod_add`. Apple TV+'s *Timberlake* and *MELANIA the Series* are out. The famous-person rule is off (`VOD_FAME_WIKIS=20` switches it back on). Podcast, live-tour and comedy shows never count.
- English only, except big foreign cinema hits (10,000+ IMDb votes). No anime, no concerts, sports events or TV specials.

**Series**
- **New series and new seasons** go in on the season premiere (that day's night run, before most services drop at midnight Pacific).
- Major services' own shows, and BBC, ITV, Channel 4 and BritBox: **day one**.
- Returning seasons need **10,000+ IMDb votes** (BBC/ITV/Channel 4: 3,000+).
- Out: reality and game shows (except big franchise spin-offs like Squid Game: The Challenge or Love Is Blind), talk and news shows, awards, events, podcasts, and kids' shows unless they're a big franchise.

**People waiting for it:** a film or new series that misses the rules above (no known lead, a doc elsewhere) still goes in if it was on **300+ Trakt lists** by release day: the shows people are actually waiting for (*The Rookie: North*, *Baywatch*, *The Rockford Files*...). A plain straight-to-VOD film (no service or major studio behind it) needs **500+**, so a shadow-dropped hit still makes it.

**Nothing goes in late.** A title that didn't qualify on release day doesn't sneak in weeks later when it gets votes.

---

## What gets into the disc lists

- **English-language, popular on TMDB:** a new film needs **300+** votes, an older film or a TV show **600+**. No anime.
- **IMDb votes count too:** TMDB has far fewer voters, so a film from this year or last also counts as popular with **5,000+ IMDb votes**, an older film with **20,000+** (*Detroit Rock City*: 486 TMDB, 42,000 IMDb), and a **major studio's day-one disc** (out within a week of the film's own release, e.g. *Batman: Knightfall Part 2*) needs no votes at all.
- **First 4K release only:** re-releases, Steelbooks, limited editions and box sets of a film already on 4K are left out, **except** a real upgrade:
  - **Dolby Vision**, when every earlier 4K disc was HDR10 only (checked on blu-ray.com);
  - a **new 4K restoration**, confirmed by the film's own announcement.
  Upgrades go in a week after release.
- **Box sets** are split into their films; **TV seasons** are added as the whole show.
- Titles ever released on 4K never go in the Blu-ray (No 4K) list.

---

## Where the dates come from

All official sources:
- **Discs:** JoBlo's release calendar, physicalmedia.news, blu-ray.com (US, UK, Canada, Australia, Germany, France, Spain and Italy), releases.com and HD Report.
- **VOD:** TMDB release dates (every country), blu-ray.com's digital calendar, DVDsReleaseDates, Rotten Tomatoes "at home" and What's on Netflix.

If a site is down, what it gave last time is kept.

---

## When it runs

| Part of the day (UTC) | What |
|---|---|
| **00:00–11:59** | Everything: all four lists, once |
| **12:00–23:59** | Everything again, once, after the US midnight-Pacific releases |

GitHub tries at 17 minutes past **every hour**, because it sometimes starts scheduled runs hours late or skips them. The first try in each half of the day does the work; the others stop within a minute. If a run fails, the next hour tries again.

Each run:
1. runs the tests;
2. reads the sources and matches every title on TMDB;
3. updates MDBList **only if something changed**;
4. writes a full report on the run's **Summary** page (what was added, removed or left out, and why).

Extra jobs:
- **Weekly:** each list is checked against mdblist.com and repaired if it was edited by hand.
- **MDBList daily limit:** if a run hits it, progress is saved and the next run carries on.

---

## Run your own copy

1. **Fork** this repo.
2. On mdblist.com, create four **static** lists with exactly these names:
   - `Latest 4K Blu-ray Releases`
   - `Latest Blu-ray Releases (No 4K)`
   - `All 4K Blu-ray Releases (2016-)`
   - `Latest VOD Releases`
3. In your fork, add these secrets under **Settings → Secrets and variables → Actions → Secrets**:
   - `TMDB_API_KEY`
   - `MDBLIST_API_KEY`
   - `TRAKT_CLIENT_ID` (optional: a free Trakt app's Client ID, for the "people waiting for it" rule)
4. Under **Variables**, set `VOD_LIVE` = `1` (VOD list on) and `VOD_TV` = `1` (series in it too).
5. Go to **Actions → Update MDBList → Run workflow** for the first run. After that it runs by itself.

Keys only ever go in GitHub secrets, never in the code.

---

## Fixing titles and adding your own

Everything you'd edit is in **`fixes.json`**. You never need to touch the script.

- **`fixes`**: corrects a title the script gets wrong. Give a better search with a year, an exact IMDb id, the films in a box set, or `{"skip": true}`. The `_help` section shows each form.
- **`vod_skip`** / **`vod_add`**: IMDb ids kept off the VOD list, or let into it whatever the rules say (while within its 30 days). `vod_add` also takes a plain title for a film with no IMDb page yet (matched without year, case or punctuation; e.g. "Time For Teletubbies", Sundance 2027).
- **`manual_adds`**: always adds a title to the disc lists, e.g.
  ```json
  {"date": "2026-12-08", "title": "Jerry Maguire (1996)"}
  ```

A mistake in the file (a missing comma, say) doesn't break anything. The last good version is used and the Summary tells you what's wrong.

---

## Trying changes safely: the Simulation

**Actions → Simulation → Run workflow** does a full run but **never touches MDBList**. Its Summary shows exactly what each list would hold, and what was left out and why.

- Its report starts with **Coming up**: every release that qualifies over the next 30 days, with dates. These are only shown; each is added to your lists the day before its release, as usual.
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
| `LOOKAHEAD_DAYS` | `2` | Days ahead to include, counting today (2 = the day before) |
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

## Outside timer (optional, not set up)

The update already tries every hour (GitHub sometimes starts scheduled runs hours late or not at all), so this isn't needed. If GitHub ever stops starting scheduled runs altogether, cron-job.org can start the update instead, three times a day. A timer call never doubles up: if that kind of run already finished recently, it does nothing.

1. **GitHub token:** GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token. Name it `cron-job timer`, expiry up to a year, **Only select repositories** → `GeneraIDischarge/joblo-4k`, Repository permissions → **Actions: Read and write**. Copy the token (it's only shown once). Don't put it in the repository or in chat.
2. **cron-job.org:** make a free account, set your time zone to **UTC** (Settings), then create three cron jobs, all the same except the time and body:
   - URL: `https://api.github.com/repos/GeneraIDischarge/joblo-4k/actions/workflows/update.yml/dispatches`
   - Advanced → Request method **POST**
   - Headers: `Authorization` = `Bearer YOUR_TOKEN`, `Accept` = `application/vnd.github+json`, `Content-Type` = `application/json`
   - Body and time:
     - every day **00:40**: `{"ref":"main","inputs":{"slot":"17 0 * * *"}}`
     - every day **12:40**: `{"ref":"main","inputs":{"slot":"17 12 * * *"}}`
     - every day **18:45**: `{"ref":"main","inputs":{"slot":"23 18 * * *"}}`
3. Press **Test run** on one: it should answer **204**. In GitHub → Actions → Update MDBList a run appears.
4. When the token expires, make a new one the same way and paste it into the three jobs.

