# Handover: where this project stands

A record of every decision and what to expect, so any later session (or you) can pick up from here.
If something goes wrong, open a new Claude Code session on this repo and say: **"read HANDOVER.md, then look at the last Update MDBList run"**.

## Standing rules (decided by the owner)

- **JoBlo is the main source.** Every month in the window is always tried. Its block on GitHub is **never** worked around: a refused month gets a retry a few seconds later and one more at the end of the run (the same request), then the backup sites cover it.
- Backup sites, in priority order: physicalmedia.news, blu-ray.com, releases.com, HD Report.
- Push straight to `main`, no pull requests. The repo stays private; keep Actions minutes low.
- English-language titles only. TV goes in as the whole show. US release dates.
- Daily run: **00:17 UTC** (just after the MDBList limit resets at UK midnight).

## The MDBList lists (all STATIC, exact names)

| List | Holds |
|---|---|
| Latest 4K Blu-ray Releases | First-time 4K releases from the last 12 months (by calendar month), up to a week ahead (today and the next 6 days). **Re-releases of films already on 4K are left out**, plain ones included, and the film stays at its **first** 4K date (decided 6 Dec: the plain-re-release rule, `NEW_EDITIONS=1`, let in too many same-disc repeats, e.g. A24 retail discs of films already out on 4K). **Dolby Vision upgrades are listed** (decided 6 Dec): when blu-ray.com's disc specs show the re-release has Dolby Vision and every earlier 4K disc of the film was HDR10 only, it goes in a week after its release date (`DV_WAIT_DAYS=7`), listed at that release date and marked "re-release: adds Dolby Vision" in the Summary (`DV_UPGRADES=1`; each disc page is read once and its answer kept in `cache.json` under `__dolby_vision__`; disc ids under `__4k_discs__`, filled by one extra pass over blu-ray.com's calendar back to 2016 on the first run after this change, ~120 pages). While it waits its week it's in neither 4K list, and the Summary gives the date it goes in. The new disc is found under the source's name or TMDB's title, with blu-ray.com's year allowed to be one off. **New 4K restorations are listed too** (decided 6 Dec, `RESTORATION_UPGRADES=1`): the film's announcement on physicalmedia.news (found through its article search) must name the film in the headline, be about a 4K disc, give the film's year, be written within a year of release, say "new 4K restoration / new 4K master / newly restored in 4K" (not a 1080p disc from a 4K scan), and not say it's the restoration already out. Answers kept under `__new_restoration__`; with no article it's asked again nightly for up to a month after release. The same one-week wait applies. Any other real upgrade goes in as a manual add. TV shows and manual adds are exempt from the first-time rule. |
| Latest Blu-ray Releases (No 4K) | Regular Blu-rays of titles that have **no** 4K release, from January 2026 on. Titles **stay** after 12 months (it grows, newest first) until the title comes out on 4K; then it's taken off and shows in a 4K list instead. |
| All 4K Blu-ray Releases (2016-) | 4K releases from **before** the 12-month window, back to 2016. Never overlaps Latest 4K. On the 1st of each month the oldest month leaves Latest 4K and moves in here (only titles still listed then). Rebuilt newest-first on the first run of each month; new titles otherwise go at the bottom. Titles are never removed, except one now back in Latest 4K. |
| Latest VOD Releases | **LIVE since 8 Dec** (`VOD_LIVE=1`; first fill: 52 films). To keep one film off: add its IMDb id to `vod_skip` in fixes.json (Breaking Spencer Matthews, 43 votes); to let one in whatever the rules say: `vod_add` (Avedon). Test with Actions → Simulation (tick *use TMDB* + *VOD only*, a few minutes) and Test sources (*vod probe*). Owner's definition: the **first time a film can be watched at home, anywhere in the world, on any service** (streaming incl. Netflix, rent or buy); country doesn't matter, but **English-language films only**, except a non-English **cinema** film with **10,000+ IMDb votes** (from an Asian country: **25,000+** votes and a US/UK cinema release first, e.g. Hope; **South Asian languages/countries never**: Hindi, Tamil, Telugu..., as fan campaigns inflate votes) (an English dub is assumed at that many votes: owner agreed, not checked). Goes in **the day before** its release date (`VOD_AHEAD_DAYS=1`), never earlier, when a source has the date by then; otherwise the night after. Stays 30 days (`VOD_DAYS=30`). **Two runs a day once live**: the full nightly run (00:17 UTC, backups 02:17 and 04:17) and a short **VOD-only midday run (12:23 UTC, backups 14:23 and 16:23, ~7 min)**; GitHub starts scheduled runs hours late, so whichever time starts first does the work and the others stop within a minute (cache.json `__last_run__` / `__last_vod_run__`) that catches films out during the day; the midday run is skipped entirely (no Actions minutes) until the repository variable `VOD_LIVE` is `1`. Going live = create the static list on mdblist.com, then set Settings → Secrets and variables → Actions → Variables → `VOD_LIVE` = `1`. Minutes: ~44 min nightly + ~7 midday ≈ 1,530/month, inside the free 2,000. Each film is labelled **Cinema → VOD**, **Streaming (service)**, **Limited cinema → Streaming (service)** (only a short awards-type cinema run, then a major service, e.g. The Mosquito Bowl: follows the streaming rules, so day one with no votes if the service made it or a known actor leads it; otherwise 1,000 votes, as it did play in cinemas) or **Straight to VOD**; the run's summary also shows the films **coming in the next 7 days** (`VOD_UPCOMING_DAYS`), in two groups: Cinema → VOD and Streaming (owner: two upcoming lists). Every list's nightly summary also shows its next 7 days: what's out soon / entering, and what's **leaving** (the 4K and Blu-ray lists drop a whole month on the 1st; VOD films leave once older than 30 days). Not JoBlo. A film's date is the **earliest** any source gives: TMDB "Digital" dates in every country, blu-ray.com's digital calendar, DVDsReleaseDates, Rotten Tomatoes "at home", What's on Netflix (upcoming, with original / licensed). releases.com's VOD calendar is blocked from GitHub. A film out at home before the window (digital, on DVD/Blu-ray, or shown on TV, anywhere) never counts as new; for films about to go in, blu-ray.com search is also checked for an earlier Blu-ray (TMDB missed Eureka's), remembered in `__vod_discs__` (no disc found: looked up again after 7 days). Popularity: **1,000+ IMDb votes** (IMDb's public ratings file), **for cinema films only**: a film with no cinema release first goes in only on day one as a service's/major studio's own film (or a known-lead pickup); it never goes in late on votes (owner: "we don't wait for votes, only cinema ones"), EXCEPT a major streaming service's **own production** (owner: "proper productions from proper studios and services"): its production company (not a TMDB release note, which only says where it streams; but a film a major service only streams goes in on day one too if one of its top 3 billed actors is known: in 3+ films or TV shows with 1,000+ TMDB votes, e.g. The Gallerist with Natalie Portman) names Netflix / Amazon MGM / Apple / Disney+ / Max / Hulu / Paramount+ / Peacock / Sky (any Sky arm: Sky Cinema, Sky Original, Sky Studios, Sky UK, Sky Deutschland, Sky Italia...; not Skydance) / AMC+, or What's on Netflix says original; no cinema release first; feature length (70+ min); not a stand-up special; these need **no votes**. A **documentary** on a major service goes in on day one only if what it's about is famous: the title (or the name before its colon) or its FIRST billed person (not interviewees further down: AOC let in 14TH, Woody Harrelson the Darius Rucker doc) has **700,000+ English Wikipedia views a year** (`VOD_FAMOUS_VIEWS`; owner raised it from 300k on 8 Dec after Spencer Matthews (458k) let in a 43-vote doc: in at 700k e.g. Derek Hough 734k, Billie Jean King 915k; out e.g. Darius Rucker 650k, Stacey Abrams 384k; works for athletes, musicians, bands, events, not just actors: e.g. Russell Brand: Open Secret, Rob Lowe: The Outsider), never late on votes. EXCEPT **true-crime documentaries** (TMDB Crime genre, or a keyword like murder, serial killer, true crime, cult, fraud, heist) on a major service: day one with **no** fame test (owner: "pretty good and popular"). Films already in the list are always looked up again, as TMDB's searches don't return every film every night. Smaller services' own films (The Roku Channel, Shudder, MUBI, Starz, Tubi) go in **on day one only if a known actor leads them** (a top-3 billed actor in 3+ films/TV shows with 1,000+ TMDB votes; Tubi 2+, as Tubi films are low-budget but popular: Sidelined 3), otherwise they're left out; no late entry, since the list is about the latest (`VOD_SMALL_SERVICES`). Lionsgate+ has no exclusives, so isn't one. A **major studio's straight-to-VOD film** (Warner Bros./DC, Disney/Pixar/Marvel/Lucasfilm, 20th Century, Universal/DreamWorks/Illumination, Sony/Columbia, Paramount/Nickelodeon; not their cheap DTV arms like Universal 1440) also goes in on day one with no votes (`VOD_MAJOR_STUDIOS`; e.g. Batman: Knightfall Part 2), and TMDB is searched by those studios with no vote minimum (sudden streaming releases have 0 votes on day one; Christmas originals are fine). **Left out entirely**: concerts, wrestling and other sports events, TV specials (variety, holiday specials). Old films: a film first released more than 3 years before its "first" home date is a TMDB slip (Clue 1985), but a festival film first out at home a year or two after its premiere is let in. No anime, films only. |
| VOD: TV (TEST ONLY, `VOD_TV=1`; the real runs don't add TV yet) | A new series' first season, or a new season, goes in the day before its TMDB season premiere, 30 days, as a show. Same rules as films (owner, 8 Dec): a major service's own show (incl. **BritBox**, **BBC** (and BBC-owned UKTV: U&Alibi, U&Dave...), **ITV** and **Channel 4**, owner): day one; smaller services: known lead; doc series: famous subject or true crime. TV channels (ABC, NBC, CBS, FX...): a new season if the show has **10,000+ IMDb votes**, a new series with a known lead. Non-English: a new season if the show has 10,000+ votes (Asia 25,000); a new series only from a major service with a known lead; South Asian and anime never. Out: reality/game shows, talk and news shows (owner), events/awards/podcasts, kids' shows unless a big franchise (Star Wars, Marvel...) or a returning show with 1,000+ TMDB votes (SpongeBob counts: owner). A **returning season** goes in only if the show has **10,000+ IMDb votes**, whoever makes it (owner: not "small returnings"; `TV_RETURNING_VOTES`); BBC, ITV and Channel 4: **3,000+** (mostly UK viewers; I, Jack Wright 4,371; `TV_UK_RETURNING_VOTES`). Nothing goes in late. Test: Actions → Simulation, tick *use TMDB*, *VOD only*, *VOD: include TV*. |

## Popularity rules (TMDB votes)

- **New film** (made the year of its disc release or the year before): **300+** votes.
- **Older film**: **600+** (a 1,000 bar with a 400 grace: `VOTE_GRACE=400`).
- TV on the Blu-ray list: 600+. 4K TV: 300+ if new, 600+ if older.
- "New" is judged by the **release date**, not today, so nothing drops out on New Year's Day.
- Same rules for JoBlo and the backups. Manual adds skip all filters.
- Manual adds right now: **The Crippled Masters (1979)** on 2026-05-26 (cult film, 34 votes, Chinese-language on TMDB) and **Jerry Maguire (1996)** on 2026-12-08 (was already there).

## First real run: done (6 Dec 2026)

GitHub's 00:17 schedule hadn't started by 00:19 (it often runs late at midnight UTC; that night it came at 07:36), so
it was started by hand: 361 / 101 / 1,707 titles, 110 MDBList calls, 20 minutes, nothing needing attention.
Bugs found and fixed that day: the tests failing once `cache.json` existed (stopped the 07:36 run), a JoBlo month
that can't be read losing a title JoBlo lists in two months, and films left out for language (e.g. the Sergio
Leone Kino 4Ks) not counting as "already on 4K", which let a box set of them in as first-time 4K. The night after,
about 2,950 already-rejected titles are looked up once more to save their IMDb ids (adds roughly 10 minutes, once).
4K and Blu-ray dates: the **earliest official date in any country** (blu-ray.com's calendars for UK, CA, AU, DE, FR, ES, IT; owner, 8 Dec: Spider-Man: Brand New Day UK 14 Dec, US 15 Dec), still added 7 days before. Owner decided then: no backup schedule (changed 8 Dec: backup times, see VOD row); US dates; anniversary editions stay out.

## What was expected from the first real run (night of 5→6 Dec 2026)

`cache.json` was deleted on 5 Dec, so the first run starts from nothing. The lists were empty on mdblist.com.
A fresh simulation (starting from nothing, like the real run) on 5 Dec gave:

| List | Titles |
|---|---|
| Latest 4K | about 274 |
| Blu-ray (no 4K) | about 101 |
| All-time 4K | about 1,793 |

- About **120 MDBList calls**. Every list newest-first, no overlap between Latest 4K and All-time.
- About 17–25 minutes (a fresh simulation took 17; every TMDB lookup is new and blu-ray.com history back to 2016 is read once).
- JoBlo usually refuses a few months; the backups cover them. That's normal.
- Later nights: a list with no changes uses no calls. A list that changes is rebuilt so it stays newest first (MDBList adds at the bottom): about 26 calls for Latest 4K, and for the Blu-ray list about one call per run of films or shows in a row (38 at 101 titles; it grows as that list grows). All-time only adds at the bottom (about 1 call). Weekly: each list is checked against mdblist.com. First run of each month: All-time rebuild (about 130 calls).

## If it doesn't work: where to look

1. **Actions → Update MDBList → the run → Summary**: each list's titles, what was added or removed and why, notes.
2. A GitHub issue **"MDBList update needs attention"** opens for anything that needs you, and says what to do.
3. Common cases:
   - *List skipped / "create a static list named …"*: a list is missing or its name differs on mdblist.com.
   - *Daily API limit*: nothing to do, the next run carries on.
   - *TMDB failed for N titles*: TMDB down, or the `TMDB_API_KEY` secret is wrong. Lists are left untouched.
   - *"would drop from N to M titles"*: a big drop was held back. If it's real: Actions → Update MDBList → Run workflow → tick **Let a list shrink by more than half**.
   - *A title not found / box set*: add it to `fixes.json`.
   - *A wrong match or a missing cult film*: add a fix or a manual add to `fixes.json`.
4. To preview without touching MDBList: **Actions → Simulation → Run workflow** (tick *use TMDB*; tick *fresh* to start from nothing; type a date in *today* to preview a coming week). Every Simulation report starts with **Coming up**: what qualifies over the next 30 days (shown only, never added early).

## Secrets (GitHub repo settings → Secrets → Actions)

`TMDB_API_KEY` and `MDBLIST_API_KEY` only. No other keys are needed. Never put a key in the code or in chat.

## Checks in place

103 offline tests run before every update (the lists only change if they pass). They cover the vote rules, first-time 4K, the all-time list (aging out, monthly rebuild, resuming after running out of calls, cache reset), many runs across month ends, sites being down, JoBlo retries, the Blu-ray list keeping titles until a 4K comes out, Dolby Vision upgrades, the VOD list, and the tools.
Python 3.13 and library versions are pinned so an upstream release can't break the nightly run.
