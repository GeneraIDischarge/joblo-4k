![Latest 4K Blu-ray Releases](assets/banner.png)

# JoBlo 4K → MDBList

Automatically keeps an [MDBList](https://mdblist.com) list of the **latest 4K Ultra HD Blu-ray releases**, newest first, so it can be used in apps that read MDBList (Stremio, Kodi, Plex tools, Radarr/Sonarr and so on).

It runs on its own every day using GitHub Actions. Nothing needs to be changed for a new month or a new year.

## What ends up in the list

| What | Where it comes from | Rule |
|---|---|---|
| 4K Blu-ray releases | **JoBlo** 4K Blu-ray release pages (main source) | Everything JoBlo lists |
| 4K releases JoBlo missed | blu-ray.com release calendar, HD Report 4K release dates | Only popular titles (1,000+ TMDB votes) |
| Regular Blu-rays with **no 4K** | blu-ray.com release calendar | Only very popular TV shows (5,000+ votes), and very popular movies from this year or last year (5,000+ votes) |
| Your own additions | `MANUAL_ADDS` in the script | Always added |

- **Time window:** the last 12 months, up to 10 days ahead of today. It rolls forward by itself, so the oldest month drops off when a new month starts.
- **Order:** newest release at the top.
- **Box sets** (trilogies, collections and so on) are split into the individual films.
- **TV seasons** are added as the show.
- **Anime is skipped.**
- **Nothing is added twice.** If a title comes from more than one source, JoBlo wins, then the 4K backup sources, then regular Blu-ray.

## How it works

1. Reads JoBlo's 4K Blu-ray release pages for each month in the window. If JoBlo blocks GitHub, it tries backup reader services.
2. Checks blu-ray.com and HD Report for popular releases JoBlo missed. If HD Report starts a new release-dates page (for example for a new year), the script finds it through the site's search.
3. Matches every title to TMDB to get its IMDb ID. Common JoBlo typos and box sets are corrected in `FIXES`.
4. Updates the MDBList list, but only if something changed. A day with nothing new uses **no** MDBList API calls.
5. Saves what it learned in `cache.json`, so later runs are fast and don't look up the same titles again.

### MDBList API limit

MDBList limits API calls per day. The script sends up to 100 titles per call, so rebuilding a list of about 370 titles takes around 11 calls. If the limit is hit anyway, the progress is saved and the next run carries on where it stopped.

## Setup

1. On mdblist.com, create a **static** list named exactly `Latest 4K Blu-ray Releases`. Only one list should have that name.
2. In the GitHub repository, go to **Settings → Secrets and variables → Actions** and add:
   - `TMDB_API_KEY`: your TMDB API key
   - `MDBLIST_API_KEY`: your MDBList API key
3. Go to **Actions → Update MDBList → Run workflow** to start the first run. After that it runs every day by itself.

## Files

| File | What it is |
|---|---|
| `scrape_to_mdblist.py` | The main script |
| `.github/workflows/update.yml` | Runs the script every day and saves `cache.json` |
| `cache.json` | Created by the script: TMDB matches and what is already in the list. Safe to delete; the next run rebuilds the list from scratch. |
| `source_test.py` and `.github/workflows/source-test.yml` | A manual test that checks which release sites GitHub can reach. Changes nothing. |
| `requirements.txt` | Python packages the script needs |

## Settings

These are optional. Add any of them under `env:` in `.github/workflows/update.yml` to change the default.

| Setting | Default | Meaning |
|---|---|---|
| `MDBLIST_LIST_NAME` | `Latest 4K Blu-ray Releases` | Name of the MDBList list to fill |
| `MDBLIST_LIST_ID` | *(none)* | Use this list ID instead of looking the list up by name |
| `MONTHS_BACK` | `12` | How many months the list covers |
| `START_MONTH` | *(none)* | A fixed start month such as `2026-01`, instead of the rolling window |
| `LOOKAHEAD_DAYS` | `10` | How many days ahead of today to include, counting today |
| `EXTRA_MIN_VOTES` | `1000` | TMDB votes a 4K title from a backup source needs |
| `BD_SHOW_MIN_VOTES` | `5000` | TMDB votes a TV show on regular Blu-ray needs |
| `BD_MOVIE_MIN_VOTES` | `5000` | TMDB votes a recent movie on regular Blu-ray needs |
| `MAX_TMDB_ERRORS` | `10` | If more TMDB lookups than this fail in one run, the list is left untouched |
| `ADD_BATCH` | `100` | Titles per MDBList call. Set to `1` for one call per title. |
| `ADD_DELAY` | `1.1` | Seconds to wait between MDBList calls |

## When something needs attention

GitHub emails you if a run fails. The run log (**Actions → the run → run**) explains what happened:

- **`UNMATCHED: 'Some Title'`**: TMDB couldn't find a JoBlo title, usually because of a typo. Add it to `FIXES` in the script.
- **`BOX SET needs adding to FIXES`**: a box set whose films couldn't be worked out automatically. List its films in `FIXES`.
- **`0 titles` for a month**: that month's JoBlo page couldn't be read this time. The run keeps that month's titles from the last run that read it, if it has any.
- **`TMDB failed for N titles`**: TMDB was down, or the `TMDB_API_KEY` secret is wrong or expired. The list is left untouched, and the next run tries again. If it keeps happening, renew the key.
- **Daily API limit exceeded**: nothing to do. The next run carries on where this one stopped.
