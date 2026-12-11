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
| Latest VOD Releases | **LIVE since 8 Dec** (`VOD_LIVE=1`; first fill: 52 films). To keep one film off: add its IMDb id to `vod_skip` in fixes.json (Breaking Spencer Matthews, 43 votes); to let one in whatever the rules say: `vod_add` (Avedon). Test with Actions → Simulation (tick *use TMDB* + *VOD only*, a few minutes) and Test sources (*vod probe*). Owner's definition: the **first time a film can be watched at home, anywhere in the world, on any service** (streaming incl. Netflix, rent or buy); country doesn't matter, but **English-language films only**, except a non-English **cinema** film with **10,000+ IMDb votes** (from an Asian country: **25,000+** votes and a US/UK cinema release first, e.g. Hope; **South Asian languages/countries never**: Hindi, Tamil, Telugu..., as fan campaigns inflate votes) (an English dub is assumed at that many votes: owner agreed, not checked). Goes in **the day before** its release date (`VOD_AHEAD_DAYS=1`), never earlier, when a source has the date by then; otherwise the night after. Stays 30 days (`VOD_DAYS=30`). **Two runs a day once live**: the full nightly run (00:17 UTC, backups 02:17 and 04:17) and a short **VOD-only midday run (12:23 UTC, backups 14:23 and 16:23, ~7 min)**; GitHub starts scheduled runs hours late, so whichever time starts first does the work and the others stop within a minute (cache.json `__last_run__` / `__last_vod_run__`) that catches films out during the day; the midday run is skipped entirely (no Actions minutes) until the repository variable `VOD_LIVE` is `1`. Going live = create the static list on mdblist.com, then set Settings → Secrets and variables → Actions → Variables → `VOD_LIVE` = `1`. Minutes: ~44 min nightly + ~7 midday ≈ 1,530/month, inside the free 2,000. Each film is labelled **Cinema → VOD**, **Streaming (service)**, **Limited cinema → Streaming (service)** (only a short awards-type cinema run, then a major service, e.g. The Mosquito Bowl: follows the streaming rules, so day one with no votes if the service made it or a known actor leads it; otherwise 1,000 votes, as it did play in cinemas) or **Straight to VOD**; the run's summary also shows the films **coming in the next 7 days** (`VOD_UPCOMING_DAYS`), in two groups: Cinema → VOD and Streaming (owner: two upcoming lists). Every list's nightly summary also shows its next 7 days: what's out soon / entering, and what's **leaving** (the 4K and Blu-ray lists drop a whole month on the 1st; VOD films leave once older than 30 days). Not JoBlo. A film's date is the **earliest** any source gives: TMDB "Digital" dates in every country, blu-ray.com's digital calendar, DVDsReleaseDates, Rotten Tomatoes "at home", What's on Netflix (upcoming, with original / licensed). releases.com's VOD calendar is blocked from GitHub. A film out at home before the window (digital, on DVD/Blu-ray, or shown on TV, anywhere) never counts as new; for films about to go in, blu-ray.com search is also checked for an earlier Blu-ray (TMDB missed Eureka's), remembered in `__vod_discs__` (no disc found: looked up again after 7 days). Popularity: **1,000+ IMDb votes** (IMDb's public ratings file), **for cinema films only**: a film with no cinema release first goes in only on day one as a service's/major studio's own film (or a known-lead pickup); it never goes in late on votes (owner: "we don't wait for votes, only cinema ones"), EXCEPT a major streaming service's **own production** (owner: "proper productions from proper studios and services"): its production company (not a TMDB release note, which only says where it streams; but a film a major service only streams goes in on day one too if one of its top 3 billed actors is known: in 3+ films or TV shows with 1,000+ TMDB votes, e.g. The Gallerist with Natalie Portman) names Netflix / Amazon MGM / Apple / Disney+ / Max / Hulu / Paramount+ / Peacock / Sky (any Sky arm: Sky Cinema, Sky Original, Sky Studios, Sky UK, Sky Deutschland, Sky Italia...; not Skydance) / AMC+, or What's on Netflix says original; no cinema release first; feature length (70+ min); not a stand-up special; these need **no votes**. A **documentary** on a major service goes in on day one only if what it's about is famous: the title (or the name before its colon) or its FIRST billed person (not interviewees further down: AOC let in 14TH, Woody Harrelson the Darius Rucker doc) has **700,000+ English Wikipedia views a year** (`VOD_FAMOUS_VIEWS`; owner raised it from 300k on 8 Dec after Spencer Matthews (458k) let in a 43-vote doc: in at 700k e.g. Derek Hough 734k, Billie Jean King 915k; out e.g. Darius Rucker 650k, Stacey Abrams 384k; works for athletes, musicians, bands, events, not just actors: e.g. Russell Brand: Open Secret, Rob Lowe: The Outsider), never late on votes. A famous person only billed first, not named in the title, must have **2,000,000+** views (`VOD_FAMOUS_UNNAMED_VIEWS`; owner, 8 Dec: The Symphony of Dance with Derek Hough out). A documentary is also let in if **10+ critics** (Rotten Tomatoes or Metacritic, read from MDBList, one call per doc) reviewed it **by its release day** (`VOD_CRITIC_REVIEWS`; reviews that come later never count: no late entry; remembered in `__vod_critics__`; e.g. Give Me the Ball!, Avedon). EXCEPT **true-crime documentaries** (TMDB Crime genre, or a keyword like murder, serial killer, true crime, cult, fraud, heist) **on Netflix**: day one with **no** fame test (owner: "pretty good and popular"; Hulu's and Max's are often filler, The Well, so elsewhere they need fame or critics; `TRUE_CRIME_SERVICES`). Never true crime: a podcast, live-tour or comedy show (My Favorite Murder, OOBAH). Known actors count only real roles: billed in a film's top 10 or 3+ episodes of a show, no self/host/documentary credits (KILL/SAVE's lead had walk-ons only). Films already in the list are always looked up again, as TMDB's searches don't return every film every night. Smaller services' own films (The Roku Channel, Shudder, MUBI, Starz, Tubi) go in **on day one only if a known actor leads them** (a top-3 billed actor in 3+ films/TV shows with 1,000+ TMDB votes; Tubi 2+, as Tubi films are low-budget but popular: Sidelined 3), otherwise they're left out; no late entry, since the list is about the latest (`VOD_SMALL_SERVICES`). Lionsgate+ has no exclusives, so isn't one. A **major studio's straight-to-VOD film** (Warner Bros./DC, Disney/Pixar/Marvel/Lucasfilm, 20th Century, Universal/DreamWorks/Illumination, Sony/Columbia, Paramount/Nickelodeon; not their cheap DTV arms like Universal 1440) also goes in on day one with no votes (`VOD_MAJOR_STUDIOS`; e.g. Batman: Knightfall Part 2), and TMDB is searched by those studios with no vote minimum (sudden streaming releases have 0 votes on day one; Christmas originals are fine). **Left out entirely**: concerts, wrestling and other sports events, TV specials (variety, holiday specials). Old films: a film first released more than 3 years before its "first" home date is a TMDB slip (Clue 1985), but a festival film first out at home a year or two after its premiere is let in. No anime, films only. |
| VOD: TV (off until the repository variable `VOD_TV` is `1`, like `VOD_LIVE`) | A new series' first season, or a new season, goes in the day before its TMDB season premiere, 30 days, as a show. Same rules as films (owner, 8 Dec): a major service's own show (incl. **BritBox**, **BBC** (and BBC-owned UKTV: U&Alibi, U&Dave...), **ITV** and **Channel 4**, owner): day one; smaller services: known lead; doc series: famous subject or true crime. TV channels (ABC, NBC, CBS, FX...): a new season if the show has **10,000+ IMDb votes**, a new series with a known lead. Non-English: a new season if the show has 10,000+ votes (Asia 25,000); a new series only from a major service with a known lead; South Asian and anime never. Out: reality/game shows (except a big franchise's spin-off on a major service: Squid Game: The Challenge, Fallout's competition show, Love Is Blind, I'm a Celebrity, owner; `BIG_FRANCHISES`; a returning one needs **20,000+** IMDb votes, on BBC/ITV/Channel 4 **10,000+**), talk and news shows (owner), events/awards/podcasts, kids' shows unless a big franchise (Star Wars, Marvel...) or a returning show with 1,000+ TMDB votes (SpongeBob counts: owner). A **returning season** goes in only if the show has **10,000+ IMDb votes**, whoever makes it (owner: not "small returnings"; `TV_RETURNING_VOTES`); BBC, ITV and Channel 4: **3,000+** (mostly UK viewers; I, Jack Wright 4,371; `TV_UK_RETURNING_VOTES`). Nothing goes in late. Test: Actions → Simulation, tick *use TMDB*, *VOD only*, *VOD: include TV*. |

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
releases.com blocks GitHub ("Just a moment..." check, since 7 Dec 2026): only a quiet note on the run summary now, not the "needs attention" issue (`QUIET_SOURCES`); the other sources cover it. 4K and Blu-ray dates: the **earliest official date in any country** (blu-ray.com's calendars for UK, CA, AU, DE, FR, ES, IT; owner, 8 Dec: Spider-Man: Brand New Day UK 14 Dec, US 15 Dec), still added 7 days before. Owner decided then: no backup schedule (changed 8 Dec: backup times, see VOD row); US dates; anniversary editions stay out.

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

## Reading less on most nights (9 Dec 2026)

Past months hardly change, so most nights JoBlo and blu-ray.com's calendar are read only from **21 days back** onwards (`RECENT_READ_DAYS`); older months use what was saved (`__joblo_months__`, `__past_seen__`). **Every month is read again once a week** (`FULL_READ_DAYS=7`, `__last_full_read__`), on the 1st of each month, or by hand with the env `FULL_READ=1`. Saves several minutes of Actions time a night (owner: "what's the point of reading it every day if we already know them"). (The December/January pause is gone since the repo went public: see the schedule below.)

## Documentaries without Wikipedia (9 Dec 2026)

Owner: Wikipedia is no longer used as a source (it refused the year simulation's hundreds of lookups; TMDB's person popularity was tested as a substitute and is useless: Tyson Fury 0.6, Derek Hough 1.3, Beyoncé 1.5). The famous-subject test is gone (`famous_doc` now always says no). A documentary, film or series, goes in only: as a **Netflix true-crime** doc (day one), with **10+ critic reviews** (Rotten Tomatoes or Metacritic, via MDBList) by its release day, or by `vod_add`. Everything above about Wikipedia views (700k, 2M, `__vod_famous__`) is history.

Later the same day (owner: popular docs like Tyson Fury, Rob Lowe: The Outsider and Stephen Curry can't be lost): **every documentary from Netflix, Disney+, Prime Video or Apple TV+ goes in on day one** (`DOC_SERVICES`; Max was left out by the owner), except podcast, live-tour or comedy personality shows (`host_led`). Docs from anywhere else need 10+ critic reviews by release day, or `vod_add`. 

**Only the big documentaries (9 Dec, late, owner: "remove all documentaries, but only the big big ones"; "Tyson Fury is a popular doc"):** `big_service_doc` now also needs `named_subject(f)`: someone in the doc's own TMDB cast (top 15) is named in its title (full name as whole words, surname of 4+ letters, or a 4+ letter first name opening the title: MELANIA the Series). Checked on real TMDB casts: in Tyson Fury, Rob Lowe: The Outsider, Stephen Curry, Russell Brand: Open Secret, MELANIA, The Trials of Karen Read, Avedon; out The Elite: Army Rangers, World War II: Behind Enemy Lines, The Boy Who Stole Billions, Primetime Preacher$, The Symphony of Dance (Give Me the Ball! still in on critics). Netflix true crime no longer goes in on day one by itself (`TRUE_CRIME_SERVICES` is empty). Not documentaries, so not affected: The Murder of JonBenet Ramsey (drama), Collect & Praise (comedy), The Witch Farm (drama). Trakt 300+ lists and 10+ critic reviews still let any doc in.



**Docs only via Trakt (9 Dec, owner's last word: "no docs like that, only popular via Trakt", after the named-after rule let in Darius Rucker: They Called Me Hootie, 75 votes):** no documentary goes in on day one any more (`DOC_SERVICES` empty, `TRUE_CRIME_SERVICES` empty) and critic reviews no longer let one in (`VOD_CRITIC_REVIEWS` defaults to 0; set 10 to switch back on). A documentary, film or series, from any service, goes in only with **1,000+ Trakt lists** by its release day (`TRAKT_MIN_LISTS_DOC`; owner raised it from 300 the same night), or by `vod_add`. `named_subject` is kept but unused.

(Tried and undone the same night: making a big service's new doc SERIES need 300+ Trakt lists. It would have dropped series the owner wants, e.g. MELANIA the Series (20 lists), Collect & Praise (178), World War II: Behind Enemy Lines (183), The Boy Who Stole Billions (208); the filler they dislike all came from Max, Hulu or Paramount+ or was host-led, which the rules already keep out.)

## Trakt: titles people are waiting for (9 Dec 2026)

Secret `TRAKT_CLIENT_ID` (the owner's free Trakt app; read-only public data). A film or show that missed the other rules for want of a **known lead**, or a **documentary** outside the day-one services, goes in if Trakt users had it on **300+ lists** by its release day (`TRAKT_MIN_LISTS`; `/shows|movies/{imdb}/stats` "lists"; remembered in `__vod_trakt__`; same no-late-entry rule as critic reviews: looked at only up to the release day, or once for a title already in the list). Why 300: Trakt's 40 most anticipated new shows all had 300+ (The Rookie: North 2,945, Baywatch 2,487, The Rockford Files 1,376, Sunset P.I. 942); titles that slipped in before had few (My Favorite Murder 36, The Well 55, KILL/SAVE 31). A plain straight-to-VOD film (reason "straight to VOD", no service or major studio) needs **500+** (`TRAKT_MIN_LISTS_VOD`): shadow drops people wait for. Note: rent/buy films only reach this check if TMDB has 10+ votes (`VOD_SCAN_VOTES`) or a service/studio finds them.



## Cinema films: 1,000 votes by release day, never later (9 Dec 2026)

Owner (Mary Magnum: Jiu-Jitsu Nun, 50 votes): a cinema film that doesn't have its 1,000 IMDb votes (non-English: 10,000 / 25,000) by its release day never goes in, even if it gets them later. The first run on or after a film's release date saves its vote count (`RELEASE_VOTES`, cache.json `__vod_release_votes__`) and only that count is checked from then on; films already in the list are left alone. The summary's upcoming list now says "needs 1,000 IMDb votes by its release day, or it never goes in".


## Limited cinema is judged by the US and UK (9 Dec 2026)

Ray Gunn (Skydance Animation; limited in the US and UK on 4 Dec, Netflix worldwide on 18 Dec, but wide in Australia, Germany, Korea and South Africa) was treated as a cinema film needing 1,000 votes. `cinema_types(f, day)` now judges wide vs limited by the US/UK releases when either country has one (other countries only if neither has), so it is Limited cinema → Streaming (Netflix) and goes in on day one with its known leads (Sam Rockwell, Scarlett Johansson).


## Non-English streaming films via Trakt (9 Dec 2026)

Owner (Troll, Troll 2 on Netflix: 5,848 and 2,358 Trakt lists today): a non-English film that skipped cinemas goes in with **1,000+ Trakt lists** by its release day (`TRAKT_MIN_LISTS_FOREIGN`); never South Asian languages. To find them before they have votes, TMDB is also searched per big service (Netflix, Prime Video, Apple TV+, Disney+; US, flatrate) with no language filter. Non-English cinema films still need 10,000+ IMDb votes (Asian 25,000+) by release day.


## Review fixes (9 Dec 2026, no runs)

- Trakt rescue for documentaries now only for docs left out by the doc rules (reason: documentary / straight to VOD / not popular). Before, any doc with 1,000+ lists got in whatever the reason: a concert film, a TV-channel doc, a reality show.
- Trakt rescue for non-English streaming films: never anime, never South Asian, and only films from this year or last (an old foreign film a service just added would have thousands of lists).
- Trakt counts before release are looked up again each night (keeping the highest), instead of being frozen once they passed 300: a doc needs 1,000 and could reach it by release day.
- Release-day votes: a cinema film first seen more than 2 days after its release day gets -1 ("first seen after its release day: no late entry") and never goes in. Not on the first run that saves release-day votes (no history yet) and not in simulations (`RELEASE_STRICT`).


## Famous documentaries via Wikidata (9 Dec 2026)

Owner: big celebrity docs (Russell Brand: Open Secret, Rob Lowe: The Outsider, Tyson Fury, Louis Theroux: Inside the Manosphere with HSTikkyTokky) have few Trakt lists (57-168), so the 1,000-list rule missed them; "look into who is making the doc" too. Now a doc from Netflix, Disney+, Prime Video or Apple TV+ goes in on day one if a person named in its title (every cast member the title names: in Tyson Fury, Paris Fury is billed first) or its director (films) / creator (series) has a Wikipedia article in **20+ languages** (`VOD_FAME_WIKIS`; checked 9 Dec: Melania Trump 113, Stephen Curry 74, Rob Lowe 51, Russell Brand 45, Richard Avedon 34, Louis Theroux 21 in; Darius Rucker 14, Joe Berlinger 11, Liz Garbus 11, Spencer Matthews 3 out). A person with no Wikidata id on TMDB (Tyson Fury) is found on Wikidata by their IMDb id (`haswbstatement:P345`). A doc with no cast on TMDB yet (before release: Timberlake, Jean-Michel Basquiat) gets a TMDB person search on the name in its title, taking only a full-name match or a one-word title that is the person's surname (not "Love Hurts" → Courtney Love). The count comes from Wikidata (`wbgetentities` sitelinks), using the Wikidata id TMDB gives for the person (`person/{id}/external_ids`), so no name search; remembered in cache.json `__vod_fame__`. Only a few lookups a night (only such docs, each person once ever). If Wikidata can't be read, the doc is looked at again the next night, up to its release day. The left-out reason shows the best-known person and their count (e.g. "best-known person: Darius Rucker, Wikipedia in 18 languages"), and Test sources → show probe prints it too, to tune. Docs that miss it still go in with 1,000+ Trakt lists, or by vod_add.


## Streaming goes in on the day (9 Dec 2026)

Owner (Timberlake went in the day before): anything streaming (a service's film, TV, straight to VOD, limited cinema then streaming) now goes in on the run of its release date (UTC), ~8 hours before a midnight-Pacific drop when the 00:17 run starts on time; a cinema film coming home still goes in the night before (`VOD_AHEAD_DAYS`). The summary's coming-up list says "goes in on the day" or "goes in the day before".


## Discs go in the day before (9 Dec 2026)

Owner: a week ahead was too early for the 4K list. `LOOKAHEAD_DAYS` is now 2 (today + tomorrow), so a disc goes into the Latest 4K and Latest Blu-ray lists the day before its release (both lists use the same window). Tests keep running with 7 (they test the window's mechanics) plus one test for the default.


## Public repo: runs twice a day, VOD three times (9 Dec 2026)

The owner made the repo public (unlimited Actions minutes). Schedule (UTC): full runs 00:17 and 12:17, VOD-only 18:23, each with a backup 2 hours later. The check job no longer asks "did it run today?" but "did this kind of run finish in the last few hours?" (full: 5 h on `__last_run__`; VOD-only: 4 h on `__last_run__` or `__last_vod_run__`), so late starts can't block the next run. The December/January pause is gone. Tests run on every push again.

**MDBList list changes (9 Dec).** A run that only takes titles off now just removes them (the rest keep their place); a list is only rebuilt when a title has to go in above others. A title MDBList doesn't know yet (its add answers `not_found`, e.g. the new show *Alan's Universe*) used to make every check see the list one short and rebuild it; now such a title is left out until the next day (7 days until 11 Dec: owner, Garfield) (`__mdb_missing__`, `MDB_MISSING_DAYS`) and tried again. Only titles from an add MDBList answered partly `not_found` count (`__mdb_suspect__`), so a list emptied or edited by hand is still rebuilt.

**Outside timer (10 Dec).** GitHub skipped every scheduled run for 14 hours on 9–10 Dec, so cron-job.org (free) also starts the update run, three times a day: 00:40, 12:40 and 18:45 UTC. Each call is a `workflow_dispatch` of update.yml with the input `slot` set to the schedule time it stands in for (`17 0 * * *`, `17 12 * * *`, `23 18 * * *`), so it goes through the same check as a scheduled run: if that kind of run already finished in the last few hours it does nothing, and the `concurrency` group queues it behind a run still going. GitHub's own schedule stays on; whichever starts first does the work. The token is a fine-grained GitHub token for this repository only, with **Actions: read and write**, kept only in cron-job.org; it expires after a year at most, so renew it in GitHub and paste the new one into the three cron-job.org jobs. Setup steps: README, "Outside timer".

**Hourly tries (10 Dec, replaces the 6 fixed times).** update.yml's schedule is now `17 * * * *`. The check job looks at the time *now* (UTC) and the run times in cache.json: 00:00–11:59 needs one full run, 12:00–17:59 another full run, 18:00–23:59 one VOD-only run (a full run in that part counts too). If that part of the day's run already finished, the try stops within a minute; otherwise it runs. A failed run doesn't count, so the next hour tries again. Runs started by hand always go (full, or VOD only if ticked). The outside timer (cron-job.org, README) is optional now: the owner chose hourly tries instead.

**Documentaries (10 Dec): famous-person rule OFF.** The owner removed *Timberlake* (Apple TV+, Justin Timberlake: 97 Wikipedias) as not really popular, and wants docs in only when they're popular, e.g. on Trakt. Trakt can't pick out the ones the owner calls big (on 10 Dec: Timberlake 206 lists, Russell Brand: Open Secret 179, Rob Lowe: The Outsider 148, Tyson Fury 57, MELANIA the Series 20, Stephen Curry 40, Avedon 143, 14TH 192; The Murder of JonBenét Ramsey 1,404), so: a doc needs **1,000+ Trakt lists** by release day, and the ones the owner wants anyway go in by `vod_add` (Tyson Fury, Russell Brand, Rob Lowe, Avedon, 14TH). `VOD_FAME_WIKIS` defaults to 0 (off); 20 switches the Wikidata rule back on.

**Netflix docs auto enter (10 Dec).** Owner: "Netflix docs can auto enter". `DOC_AUTO_SERVICES` (default `Netflix`): every documentary on Netflix, film or series, made by Netflix or only streaming there, goes in on day one with no Trakt or fame test (not podcast/live-tour/comedy shows: `host_led`). Tyson Fury, Russell Brand: Open Secret, Rob Lowe: The Outsider, Avedon and 14TH are all Netflix docs, so they qualify without `vod_add` (left there anyway). Other services' docs: 1,000+ Trakt lists or `vod_add`.

**Two runs a day (10 Dec).** Owner: two runs a day for each list. Still tried hourly, but the day has two halves now: 00:00–11:59 and 12:00–23:59 UTC, one full run (all four lists) in each. The evening VOD-only run is gone (a run started by hand can still tick "VOD only").

**Timer workflow (10 Dec).** GitHub stopped starting this repo's scheduled runs once it went public (none after 9 Dec 11:25 UTC; switching update.yml off and on didn't help). `.github/workflows/timer.yml` keeps time instead: it starts Update MDBList every hour with `slot` set (so the check job decides: one full run per half day), and after 5 hours starts a fresh copy of itself (runs started with the repository token may start workflow_dispatch runs). `concurrency: timer` with cancel-in-progress keeps only one. Its own hourly schedule (:47) restarts it if GitHub's scheduler ever works again. If the chain breaks: Actions → Timer → Run workflow.

**New films on disc (10 Dec).** Two extra ways a NEW film (this year or last) counts as popular on the disc lists, as TMDB votes come in slowly: **5,000+ IMDb votes** (`NEW_IMDB_MIN_VOTES`; Sense and Sensibility 2026: 200 TMDB, 15,000 IMDb), or a **major studio's day-one disc**: out on disc within 7 days of the film's first release anywhere (`DAY_ONE_DAYS`), made by a VOD_MAJOR_STUDIOS studio, no votes needed (Batman: Knightfall Part 2, Warner Bros.). Older films: TMDB votes only. Knightfall Part 2 is also a manual add.

**No late entry for the new disc rules (10 Dec).** The IMDb and day-one rules only count for discs out on/after 10 Dec (`NEW_FILM_RULES_FROM`; otherwise 73 older discs back to 2018 went in), and only up to the disc's release day: a disc that passes then is remembered (`__disc_new_ok__`) and stays; IMDb votes that arrive after release don't count.

**Older films: IMDb too (10 Dec).** Owner: Detroit Rock City (1999) had 486 TMDB votes but 42,000 on IMDb. An older film on disc now also counts as popular with **20,000+ IMDb votes** (`OLD_IMDB_MIN_VOTES`; owner lowered it from 40,000), under the same terms as the other new rules: discs out from 10 Dec on, judged by release day, then remembered.

**Correction (10 Dec, later): no date limit on the IMDb/day-one disc rules.** Owner: discs the lists are missing should go in, at their own date (never at the top). So the `NEW_FILM_RULES_FROM` / release-day limits above are gone: a disc anywhere in a list's window that reaches 5,000 IMDb votes (new film), 20,000 (older film) or is a major studio's day-one disc goes in, sorted by its date. The all-time list adds newcomers at the bottom until its monthly re-sort (1st of the month).
