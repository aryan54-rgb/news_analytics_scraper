# Nashik Kumbh Mela 2027 — news corpus

A multi-publisher news corpus about the **Nashik–Trimbakeshwar Simhastha Kumbh
Mela 2027**, in Marathi and English. Each publisher is reached by whichever seam
its site actually exposes — WordPress REST, topic pages, Google News — and every
article is labelled by one shared classifier so relevance means the same thing
across sources.

Latest local export (17 October 2026): **84,521 usable articles across 169
publishers**. `data/datasets/` contains the per-publisher CSVs and a workbook
with the same article rows, including Pudhari. The merged
`data/corpus/kumbh_corpus_translated.csv` retains all 91,025 source records and
adds English bodies, model provenance and translation quality/status fields.
Original text is retained. Source changes and unresolved headlines are flagged;
`COMPLETED` is a processing status, not a language-quality guarantee. Consult
`HANDOVER.md` and the dataset README for the current validation results.

The detailed counts and translation examples below describe an older snapshot.

---

## Getting started

### Local web dashboard

On Windows double-click **News Dashboard.pyw**. On this computer you can also
use **Open News Dashboard** in the project folder. Reopen the running dashboard
at http://127.0.0.1:8765/ . It runs locally and keeps working after the tab closes.
The project virtual environment and databases described below are required.

Select publishers and choose **Run selected**, or use **Rebuild offline** to
skip collection. Selection limits collection only. Exports include all saved
sources. Stop collection interrupts active scrapers and skips export. Committed
articles remain saved. Avoid starting another run from the command line while
the dashboard is busy.

The dashboard checks progress every 2.5 seconds. For scrapers that report scan
units, progress counts days, months or queries. After two units the estimate
uses the observed rate. Otherwise approximate progress and duration use the
median of up to three recent successful runs, with older logs as a fallback.
Network delays, retries and date ranges can affect these estimates. Queued
jobs show expected runtime once started. The estimate excludes export time.
Run history lists the latest 50 dashboard runs and opens completed exports.

### Windows launcher for an existing local dataset

Double-click **Run News Pipeline.cmd** in the project folder. Use **1** to
rebuild offline from saved databases or **2** to collect news first. The
online option uses the forward sweep from October 1, 2026 through today
and updates scraper state and raw exports. A failed scraper stops the run.
Check the progress log under `logs/` and rerun after fixing the cause.

Both options require the project virtual environment, saved scraper databases
and `data/state/translation_corpus.sqlite`. They reuse saved translations,
flag missing or changed bodies and never launch SageMaker. Each successful
run creates a separate `outputs/runs/<timestamp>/` folder with publisher
CSVs, an Excel workbook and report.json. Allow several GB of working space.
Existing published datasets and corpus CSVs stay in place.

PowerShell equivalents, including a single-source collection example
(the export still includes all saved sources):

```powershell
.\.venv\Scripts\python.exe run_pipeline.py
.\.venv\Scripts\python.exe run_pipeline.py --refresh
.\.venv\Scripts\python.exe run_pipeline.py --refresh --only lokmat
```

### First-time setup

```bash
git clone https://github.com/aryan54-rgb/news_analytics_scraper.git
cd news_analytics_scraper
python -m venv .venv && .venv\Scripts\activate     # Windows
# python3 -m venv .venv && source .venv/bin/activate  # macOS / Linux
pip install -r requirements.txt
python -m pytest test_kumbh_terms.py               # 43 tests, should all pass
```

### Getting the data

**The datasets are not in this repository.** They are full article text from
commercial publishers, which is not ours to redistribute — so this repo holds
the code that produces them, and the CSVs are shared separately (ask Aryan for
the Drive folder).

Two ways to get a corpus locally:

1. **Ask for the data drop.** Unzip it so that `data/` sits beside `scrapers/`
   and `pipeline/`. Everything then works with no scraping.
2. **Build it yourself.** `data/` is created automatically on first run:

   ```bash
   python scrapers/wp_deep.py https://www.deshdoot.com --name deshdoot
   python scrapers/lokmat_kumbh_scraper.py --mode topics
   python pipeline/build_corpus.py
   python pipeline/relabel_corpus.py
   python pipeline/export_datasets.py
   python pipeline/make_xlsx.py
   ```

   A full sweep of every publisher takes several hours. Every scraper is
   resume-safe — Ctrl-C and re-run, and it picks up where it stopped.

Be considerate when scraping: the delays and backoff in these scrapers are
deliberate. Do not remove them to go faster.

---

## Layout

```
my_scrper/
├── kumbh_terms.py        the shared vocabulary and classify(). One rule set.
├── test_kumbh_terms.py   43 tests over that vocabulary
├── paths.py              where data lives; every script imports this
│
├── scrapers/             collection — one publisher, or family, each
│   ├── lokmat_kumbh_scraper.py    Lokmat, via topic pages
│   ├── timesofindia_kumbh_scraper.py  Times of India, via the static sitemaps
│   ├── toi_kumbh_scraper_v2.py    superseded TOI, via topics + Google News
│   ├── toi_kumbh_scraper.py       superseded v1, kept for its /archivelist/ notes
│   ├── wp_deep.py                 any WordPress outlet, via the REST API
│   ├── probe_sources.py           find out how a new publisher can be reached
│   ├── probe_toi.py               one-off TOI archive probe
│   └── run_outlets.sh             the WordPress sweep, in order
│
├── pipeline/             everything after collection
│   ├── build_corpus.py            fold all scraper state into one corpus
│   ├── relabel_corpus.py          recompute labels under the unified rules
│   ├── translate_corpus.py        optional: English headline columns
│   ├── export_datasets.py         split into per-publisher published CSVs
│   ├── make_xlsx.py               same data as one browsable workbook
│   ├── repair_encoding.py         undo latin-1/UTF-8 mojibake in a state file
│   └── merge_sources.py           legacy two-file merge
│
├── data/
│   ├── state/            scraper resume state (sqlite) — the source of truth
│   ├── raw/              what each scraper wrote, before merging
│   ├── corpus/           merged across scrapers
│   ├── datasets/         PUBLISHED — hand these out
│   └── archive/          superseded splits and .bak files, kept not deleted
│
├── logs/
└── debug/                saved HTML from probing, for offline re-parsing
```

Scripts are run directly from the project root and resolve their own paths, so
the working directory does not matter:

```bash
python scrapers/lokmat_kumbh_scraper.py --mode topics
python pipeline/build_corpus.py --split
python -m pytest test_kumbh_terms.py
```

---

## The pipeline

```
scrapers/*  ──►  data/state/*.sqlite  ──►  build_corpus.py  ──►  data/corpus/kumbh_corpus.csv
                        │                                                 │
                   data/raw/*.csv                                  relabel_corpus.py
                   (per-scraper                                           │
                    convenience dump)                        kumbh_corpus_relabeled.csv
                                                                          │
                                                    translate_corpus.py ──┤  (optional)
                                                                          │
                                                  kumbh_corpus_translated.csv
                                                                          │
                                                   export_datasets.py ────┴──── make_xlsx.py
                                                            │                        │
                                                   data/datasets/*.csv    kumbh_articles.xlsx
```

`translate_corpus.py` is optional and off the default path. Skip it and every
later stage runs exactly as before, minus two columns — pass
`--in kumbh_corpus_translated.csv` to the last two stages when you do run it.

`build_corpus.py` reads the **sqlite state**, not the raw CSVs: a CSV is only
written when a run finishes, so a killed or still-running scraper leaves a stale
one, while sqlite is committed per article and always current.

---

## Published datasets — `data/datasets/`

One CSV per publisher, cut from `kumbh_corpus_relabeled.csv`. UTF-8 with BOM, so
Devanagari opens correctly in Excel and Google Sheets. Rows newest first.

| Dataset | Rows | Core | Impact | Precedent | Weak | Years | Avg body | Size |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| `kumbh_timesofindia.csv` | 6,890 | 1,596 | 3,257 | 1,817 | 220 | 2015–2026 | 2,164 | 20.1 MB |
| `kumbh_loksatta.csv` | 3,600 | 1,908 | 963 | 278 | 451 | 2022–2026 | 2,772 | 30.9 MB |
| `kumbh_lokmat.csv` | 946 | 208 | 296 | 318 | 124 | 2022–2026 | 1,973 | 6.6 MB |
| `kumbh_deshdoot.csv` | 513 | 393 | 79 | 11 | 30 | 2022–2026 | 2,547 | 4.5 MB |
| `kumbh_mymahanagar.csv` | 338 | 228 | 35 | 39 | 36 | 2022–2026 | 2,970 | 3.3 MB |
| `kumbh_saamana.csv` | 338 | 212 | 53 | 33 | 40 | 2025–2026 | 2,248 | 2.7 MB |
| `kumbh_mahaenews.csv` | 237 | 189 | 14 | 29 | 5 | 2022–2026 | 2,509 | 2.1 MB |
| `kumbh_navarashtra.csv` | 1 | — | 1 | — | — | 2026 | 1,906 | <0.1 MB |
| **Total** | **12,863** | **4,734** | **4,698** | **2,525** | **906** | 2015–2026 | 2,365 | 70.3 MB |

`kumbh_articles.xlsx` (19.8 MB) is the same 12,863 rows as one workbook — a
Summary sheet of per-source tier counts, then one sheet per publisher. It is the
browsable view; the CSVs are the machine-readable one.

**Analysis set = `core` + `impact`** (9,432 rows). `weak` and `precedent` are
kept deliberately but are not Nashik-2027 coverage — see the labels below.

**2015 is in here now.** 673 Times of India rows cover the *previous* Nashik
Simhastha, peaking in July–September 2015 when it actually ran. It is the only
direct precedent for 2027 at the same site, and it is why `precedent` is now the
third-largest bucket rather than a rounding error.

### Why navarashtra has one row

Its WordPress API ignores every filter — `?search=`, `?tags=` and `?categories=`
are all dropped, so each of 16 taxonomies returned the same unfiltered 560
posts, and taxonomy discovery came back with "IPL" and "Fifa World Cup 2022".
Measured cost: ~9,000 fetches, 1 article kept. It is disabled in
`run_outlets.sh`; do not re-add it without a different seam.

---

## Labels

Two label columns, and they answer different questions.

`relevance` — the editorial label, added by `relabel_corpus.py`:

| Value | Meaning |
|---|---|
| `core` | names the event outright (कुंभमेळ / सिंहस्थ / kumbh mela), Nashik-anchored |
| `impact` | no event term, but a Nashik-area anchor plus infrastructure evidence |
| `precedent` | names the event at a **rival** host city — Prayagraj, Ujjain, Haridwar. Kept because how Prayagraj 2025 was run is planning input for Nashik 2027 |
| `weak` | Nashik-anchored but marginal |
| `junk` | vetoed — labelled, never deleted |

`is_kumbh_related` — the legacy numeric tier the scrapers write at collection
time: `1` core, `2` impact, `0` none, `-1` vetoed. Kept so a relabel can print a
before/after crosstab.

`names_event` (in `kumbh_corpus.csv`) is the honest relevance signal: tier 2
means "geo word + impact word", which on a city desk matches a lot of ordinary
local news. **Filter on `names_event` or `relevance`, not on tier alone.**

### The zodiac trap

`कुंभ` on its own is **Aquarius**. Bare `कुंभ`/`kumbh` is deliberately not a core
term, and `kumbh_terms.VETO_ANYWHERE` blocks horoscope vocabulary, because
otherwise the corpus fills with astrology columns.

*Known gap:* 2 rows in `kumbh_lokmat_raw.csv` are weekly tarot columns that slip
through. They write the signs slash-separated — `(राशी : वृषभ/सिंह/वृश्चिक/कुंभ)` —
so neither `कुंभ राशी` nor `राशीभविष्य` ever forms as a substring. Both score
`names_event=0`, so filtering on that excludes them. Adding `'टॅरो'` to
`VETO_ANYWHERE` would close it.

---

## Columns

Ordered for reading: what you sort and filter on comes first, `body` last so it
does not push everything off screen.

| Column | Meaning |
|---|---|
| `source` | publisher slug, same as the filename |
| `published_iso` | publication time, ISO-8601 — the readable one |
| `relevance` | see above |
| `headline_en` | machine translation — only after `translate_corpus.py` has run |
| `headline` | as published |
| `subheadline_en` | machine translation, same caveat |
| `subheadline` | standfirst, where the publisher has one |
| `author` | byline, often blank on wire copy |
| `url` | canonical article URL |
| `matched_keywords` | terms that fired, pipe-separated — trace a false positive |
| `names_event` | 1 when an unambiguous event term appears |
| `event_terms` | which event terms fired |
| `is_kumbh_related` | legacy tier — see above |
| `body_chars` | length of body |
| `story_id` / `content_id` | identical in every row |
| `dup_group` | near-duplicate cluster id, blank when not clustered |
| `published` | same instant as `published_iso`, epoch milliseconds |
| `body` | full article text |

Near-duplicates are **flagged, never removed**: wire copy runs near-verbatim
across publishers, and `dup_group` lets you collapse it or study it.

---

## Reading the corpus if you don't read Marathi

46% of this corpus is Marathi — 5,971 of the 12,863 published rows. It was 80%
before the Times of India sitemap collection; that source is English throughout
and is now the largest single publisher, so more than half the corpus reads
directly. What remains is less of a wall than it looks.

**Every quantitative question already works, untranslated.** `source`,
`published_iso`, `relevance`, `is_kumbh_related`, `body_chars`, `names_event`
and `dup_group` are all language-neutral, and `matched_keywords` / `event_terms`
carry English terms (`kumbh mela`, `simhastha`, `sadhugram`, `nashik`) even on
Marathi rows — so you can see *why* a row was kept without reading it. Coverage
over time, publisher mix, tier distribution, precedent-vs-core: none of it needs
a translation. `timesofindia` is English throughout if you want readable bodies.

**What is blocked is scanning** — picking which stories to open. That is what
`translate_corpus.py` fixes. **No API key, no paid service**; pick one of two
free backends.

```bash
pip install deep-translator                    # default backend

python pipeline/translate_corpus.py --dry-run  # time the job first
python pipeline/translate_corpus.py --limit 40 # eyeball the output
python pipeline/translate_corpus.py            # the bulk, ~5 h
python pipeline/export_datasets.py --in kumbh_corpus_translated.csv
python pipeline/make_xlsx.py       --in kumbh_corpus_translated.csv
```

It adds `headline_en` and `subheadline_en` and leaves the Marathi untouched.
11,916 distinct strings, ~1.96M characters. Junk rows are skipped by default
because `export_datasets.py` drops them anyway.

| Backend | What it is | Measured here |
|---|---|---|
| `deep` (default) | deep-translator → Google's free web endpoint | **best quality**, 0.65 strings/s ≈ **5.1 h**, ~0.8% transient failures |
| `nllb` | `facebook/nllb-200-distilled-600M` run locally | offline and reproducible, 0.4 pieces/s ≈ 13.1 h (`--beams 1` ≈ 5.8 h) |

`nllb` needs `transformers torch sentencepiece` and a one-time ~2.4 GB model
download, after which it never touches the network. On Windows install torch
into a venv at a short path — `python -m venv .venv` — or it overruns MAX_PATH
and fails half-written.

**The two share one cache**, which is the useful part: run `deep` for the bulk,
then `--backend nllb` to fill whatever `deep` refused. The second run only sees
the misses.

Four things to know about the result:

- **Bodies stay Marathi.** This makes the corpus *navigable*, not readable. The
  bodies are 15.5M characters, about eight times the work, and were left out
  deliberately.
- **Neither backend is a frontier model, and it shows.** On the same 24
  headlines NLLB read कांदा (onion) as "Peanut", ऊस गाळप (sugarcane crushing) as
  "wheat flour season", and पालकमंत्री (Guardian Minister) as "Minister of
  Paternity". deep-translator got all three right and is still not error-free.
  Use these columns to decide what to open; **never quote from them** — check
  the `headline` column sitting right beside it.
- **Translation does not change relevance.** A junk row in English is still
  junk. `relevance in ("core","impact")` still does the filtering.
- **Rerunning is cheap.** Every string is cached by SHA-256 in
  `data/state/translation.sqlite`, and the run commits as it goes, so Ctrl-C
  costs at most one batch.

---

## Scraper state — `data/state/`

The source of truth. Resume-safe: re-running a scraper skips everything in
`seen` and costs only new articles.

| File | Articles | URLs visited | Publishers | Size |
|---|---:|---:|---|---:|
| `kumbh_wp.sqlite` | 5,488 | 14,210 | loksatta, mymahanagar, saamana, mahaenews, navarashtra | 56.9 MB |
| `toi_state.sqlite` | 1,567 | 2,373 | timesofindia | 7.7 MB |
| `timesofindia_state.sqlite` | 6,366 | 8,553 | timesofindia | 29.8 MB |
| `lokmat_state.sqlite` | 962 | 4,044 | lokmat | 8.9 MB |
| `multi_state.sqlite` | 706 | 992 | deshdoot | 6.9 MB |

"URLs visited" exceeds "articles" because listing pages carry site-wide trending
rails alongside their real results; those are fetched once, rejected, and never
paid for again.

### Two Times of India scrapers

`toi_state.sqlite` was produced by `toi_kumbh_scraper_v2.py`, which came from
outside this project. `timesofindia_kumbh_scraper.py` replaces it and was written
against a fresh probe of the site; both write `source = timesofindia`, and
`build_corpus.py` dedupes on URL with the newer file listed first, so the two
merge into one publisher rather than double-counting.

Keep the old state file. Its 1,567 rows are real coverage, and re-collecting them
costs a day. What the replacement changes for anything collected from now on:

| | v2 (inherited) | this one |
|---|---|---|
| deep history | Google News RSS, now serving opaque `CBMi…` links | static sitemaps, 582 city shards back to 2000 |
| earliest practical reach | ~2023 | 2014, so the **2015 Nashik Simhastha** is in range |
| topic seeds | 11, of which 5 are the trending rail, not a topic | 5 verified, re-checked at run time |
| SEO rail in body | kept — `Also Check: Gold Rate in Nashik │ …` | stripped |
| body selector | `div._s30J`, a hashed CSS-module name | `div[data-articlebody]` |
| date filtering | after fetching the article | off `<lastmod>`, before fetching |

The two "kept" rows above describe data already in the corpus. The 2015 gap is
the one worth acting on — it is the last time Nashik hosted this event.

**Collected so far** (`--mode sitemap --slug-only`, 2015 and 2023-01 onward):
6,366 articles, 8,553 URLs examined, zero fetch failures. By year — 2015: 700,
2023: 942, 2024: 1,673, 2025: 2,333, 2026: 718. Of the inherited scraper's
1,567 rows, 746 were re-collected and the newer copy won the URL dedupe.

Two windows are still uncollected, both cheap to add later because the state
file is resume-safe: **2016–2022** (`--start 2016-01-01 --end 2022-12-31`), and
the tier-2 impact rows that `--slug-only` skips by construction — drop that flag
to sweep the whole Nashik city desk, at roughly six times the fetches.

---

## Raw scraper output — `data/raw/`

What each scraper wrote directly. Superseded by the corpus for analysis, useful
for debugging a single collector.

| File | Rows | Publishers | Years | Notes |
|---|---:|---|---|---|
| `kumbh_timesofindia_raw.csv` | 6,366 | timesofindia | 2015, 2023–2026 | from `timesofindia_kumbh_scraper.py` |
| `kumbh_wp.csv` | 5,488 | the 5 WordPress outlets | 2022–2026 | from `run_outlets.sh` |
| `kumbh_pudhari.csv` | 1,996 | pudhari | 2021–2026 | **no body text** — headlines/metadata only, from the older `voice/scrape` collector. `make_xlsx.py` reads it from here |
| `toi_kumbh.csv` | 1,567 | timesofindia | 2025–2026 | the inherited collector; superseded, kept |
| `kumbh_lokmat_raw.csv` | 962 | lokmat | 2022–2026 | 538 tier 1, 424 tier 2 |
| `multi_news.csv` | 706 | deshdoot | 2022–2026 | |

---

## Merged corpus — `data/corpus/`

| File | Rows | Contents |
|---|---:|---|
| `kumbh_corpus.csv` | 14,343 | raw merge of all state files, tier labels as each scraper wrote them |
| `kumbh_corpus_relabeled.csv` | 14,343 | after the unified relabel; adds `relevance` and `dup_group` |
| `kumbh_corpus_translated.csv` | 14,343 | after the optional translate stage; adds `headline_en` and `subheadline_en` |

The relabel keeps every row and changes 1,627 labels. The 1,480 it marks `junk`
are what `export_datasets.py` drops on the way to `data/datasets/`, which is why
the published total is 12,863 — nothing is deleted, only withheld from the
published cut.

---

## Publisher coverage and how each is reached

| Publisher | Language | Seam | Depth |
|---|---|---|---|
| Times of India | English | static category sitemaps, `/staticsitemap/toi/category/…` | 2015 + 2023–2026, largest source |
| Loksatta | Marathi | WordPress REST | 2022–2026, deepest Marathi source |
| Lokmat | Marathi | topic pages, `/topics/<slug>/page/N/` | 2022–2026 |
| Deshdoot | Marathi | WordPress REST, true topic tags | 2022–2026 |
| MyMahanagar | Marathi | WordPress REST | 2022–2026 |
| Saamana | Marathi | WordPress REST | 2025–2026 |
| Mahaenews | Marathi | WordPress REST | 2022–2026 |
| Pudhari | Marathi | `voice/scrape` (Selenium search) | metadata only |
| Navarashtra | Marathi | WordPress REST — **broken filters** | 1 row |

Coverage is heaviest across 2025–2026: Prayagraj Mahakumbh 2025 drove national
coverage while Nashik 2027 planning ramped up locally. The Marathi sources start
in 2022 and cannot currently go earlier — WordPress REST reaches as far back as
the CMS was migrated, no further. Times of India is the exception and the only
source with 2015, the previous Nashik Simhastha; **2016–2022 is a gap for every
publisher**, and only Times of India has a seam that could fill it.

---

## Adding a publisher

1. `python scrapers/probe_sources.py --host <domain>` — is it WordPress? does it
   publish RSS? how deep does a topic query actually reach?
2. WordPress → just run `scrapers/wp_deep.py <base> --name <slug>`. Otherwise
   write a scraper in `scrapers/`, modelled on `lokmat_kumbh_scraper.py`.
3. Write the 13-column schema into a sqlite state file under `data/state/`, and
   label with `kumbh_terms.classify` — never a local copy of the rules.
4. Register the state file in `pipeline/build_corpus.py` → `SOURCES`.
5. Re-run the pipeline and update this README's tables from the new counts.

Two failure modes worth checking for explicitly, because both look like success:
a listing page that returns HTTP 200 with a **generic fallback** rather than your
topic, and a trailing URL number that looks like a story id but is a **section**
id shared by thousands of articles. Both are documented in
`scrapers/lokmat_kumbh_scraper.py`.
