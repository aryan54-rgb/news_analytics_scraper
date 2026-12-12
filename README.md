<div align="center">

# 📰 Kumbh Monitor

**Marathi and English news coverage of the Nashik–Trimbakeshwar Simhastha Kumbh Mela 2027**

Collect articles, track each scraper in a local dashboard, and export a searchable research dataset.

[![Python](https://img.shields.io/badge/Python-3.13-174E43?style=flat-square&logo=python&logoColor=white)](requirements.txt)
[![React](https://img.shields.io/badge/React-19-176B56?style=flat-square&logo=react&logoColor=white)](dashboard_app/src/App.tsx)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-174E43?style=flat-square&logo=typescript&logoColor=white)](dashboard_app/tsconfig.json)
[![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-4-176B56?style=flat-square&logo=tailwindcss&logoColor=white)](dashboard_app/src/index.css)
[![SQLite](https://img.shields.io/badge/SQLite-local-174E43?style=flat-square&logo=sqlite&logoColor=white)](paths.py)

[Quick start](#quick-start) · [Dashboard](#dashboard) · [Pipeline](#pipeline) · [Dataset](#dataset) · [Development](#development)

</div>

---

## Overview

A headline about land acquisition for the Nashik ring road might never mention the Kumbh Mela. How do you find that story without counting every local road project as festival coverage?

Kumbh Monitor separates direct coverage from stories about infrastructure, water, transport and other local developments. It also keeps coverage from previous host cities for comparison. Each article retains its source URL, original text and the keywords behind its classification.

| 22 collection jobs | 169 publishers | 84,521 usable articles |
|:---:|:---:|:---:|
| Configured in the dashboard | In the October 2026 export | After filtering out junk |

One job can discover articles from many publishers. Google News is one example. The publisher and article counts describe the **17 October 2026** export. New runs will produce different totals.

## Quick start

### Already set up on Windows?

1. Double-click **News Dashboard.pyw** in the project folder. If the server is already running, open [Kumbh Monitor](http://127.0.0.1:8765/).
2. Choose **Rebuild offline** to process saved articles, or select publishers and choose **Run selected** to collect fresh news first.
3. Review the publisher list before confirming. When the run finishes, open **Run History → Open results**.

The local server and collection continue after you close the browser tab. You can reopen the dashboard to check progress.

### First time here?

Use Python 3.13 and Git. The repository includes the compiled dashboard, so you only need Node.js if you intend to edit the frontend. Run these commands in PowerShell.

```powershell
git clone https://github.com/aryan54-rgb/news_analytics_scraper.git
cd news_analytics_scraper
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

**Article text and SQLite databases are distributed separately.** The repository contains the code and the [publisher registry](sources%20-%20Sheet1.csv). Full articles belong to their publishers.

| What you have | Where to start |
|---|---|
| Scraper databases and the translation database | Restore the supplied `data/` folder beside `pipeline/`. Check for `data/state/translation_corpus.sqlite`, then run `python dashboard_server.py`. |
| Only the published CSVs or workbook | Open them directly and use the [dataset guide](#dataset). Rebuilding requires the SQLite files. |
| Only this repository | Try the classifier below or build a small sample without the translation database. |

Try the classifier offline from the repository root.

```powershell
python -c "from kumbh_terms import relevance; print(relevance('Nashik ring road land acquisition begins'))"
```

The expected result is `impact`. Change the headline to `Nashik prepares for Kumbh Mela 2027` and the result becomes `core`.

<details>
<summary><strong>Build a small sample from a fresh clone</strong></summary>

The first command contacts Lokmat and stops after keeping up to 15 new articles. Availability depends on the publisher. If it finds no articles, check the scraper output before continuing.

```powershell
python scrapers/lokmat_kumbh_scraper.py --mode topics --limit 15
python pipeline/build_corpus.py
python pipeline/relabel_corpus.py
python pipeline/export_datasets.py --out data/sample
python pipeline/make_xlsx.py --out data/sample/kumbh_articles.xlsx
```

Open `data/sample/` for the CSVs and workbook. This path skips the saved body translation step. The build and relabel scripts read **all** available scraper databases and rewrite intermediate CSVs in `data/corpus/`. On an existing installation, use **Rebuild offline** for an isolated export.

</details>

## Dashboard

| Control | What happens |
|---|---|
| **Search, language and status filters** | Narrow the visible list. Hidden publishers stay selected. Clear the full selection before filtering if you only want the visible group. |
| **Run selected** | Refresh the checked sources, then rebuild the dataset from all saved sources. |
| **Rebuild offline** | Skip network collection and reuse saved articles and translations. |
| **Pipeline log** and individual logs | Inspect the current stage or check a particular publisher for retries, delays and errors. |
| **Stop collection** | Interrupt active collection and skip export. SQLite retains articles already committed. |
| **Run History** | Review the latest 50 dashboard runs and open successful exports on Windows. |

The dashboard checks progress every **2.5 seconds**. Scrapers with known totals report days, months or queries scanned. After two completed units, the dashboard estimates time remaining from the observed pace. Otherwise it uses the median duration of up to three successful runs.

A `~` marks an estimate. Queued jobs show their expected duration once started. Publisher delays, retries and changes in the date range affect accuracy. Estimates exclude workbook generation and verification.

> **Collection window**
>
> The [forward refresh](pipeline/run_forward_refresh.py) currently requests **1 October 2026 through the day the run starts**. Saved state helps skip previously seen articles. Individual publishers do not yet have independent start dates. Indexing delays and source-specific date filters can leave gaps in same-day coverage.

## Pipeline

```mermaid
flowchart TD
    A["Publisher sites · RSS · Google News"] --> B["Scrapers"]
    B --> C[("SQLite article databases")]
    C --> D["Clean text and remove repeated URLs"]
    D --> E["Assign relevance and flag similar headlines"]
    E --> F["Match saved translations by URL"]
    T[("SQLite translation database")] --> F
    F --> G["Exclude junk and write publisher CSVs"]
    F --> H["Build the Excel workbook"]
    G --> I["Check URLs and compare row counts"]
    H --> I
    I --> J["Timestamped results folder"]
```

The [runner](run_pipeline.py) starts collection jobs in parallel when they have separate databases. Four WordPress publishers share one database and run in sequence. A failed scraper stops the pipeline before export. Inspect its log and retry the affected source.

Each successful dashboard or command-line run creates a new folder. The published snapshot in `data/datasets/` stays intact.

```text
outputs/runs/<timestamp>/
├── kumbh_articles.xlsx    Summary and publisher worksheets
├── kumbh_lokmat.csv       One CSV per publisher with usable articles
├── ...
└── report.json            Counts, translation statuses and verification digest
```

<details>
<summary><strong>Run the pipeline from PowerShell</strong></summary>

Activate the virtual environment first. Choose one command at a time and avoid overlapping a dashboard run.

| Goal | Command |
|---|---|
| Rebuild offline | `python run_pipeline.py` |
| Refresh all configured sources | `python run_pipeline.py --refresh` |
| Refresh Lokmat and Pudhari | `python run_pipeline.py --refresh --only lokmat pudhari` |
| Refresh the English group, including Google News | `python run_pipeline.py --refresh --only english` |

The Windows menu in **Run News Pipeline.cmd** offers the first two options. Both modes require the translation database. Allow several GB of free space for temporary files and exports.

</details>

## Dataset

The October 2026 translated corpus retained **91,025 records**. The published CSVs and workbook contained **84,521 usable rows**. The examples below are illustrative headlines checked against the [shared classifier](kumbh_terms.py).

| Relevance | Example headline | October records |
|---|---|---:|
| `core` | Nashik prepares for Kumbh Mela 2027 | 17,769 |
| `impact` | Nashik ring road land acquisition begins | 55,571 |
| `precedent` | Prayagraj Kumbh Mela crowd management | 7,877 |
| `weak` | Nashik school wins quiz | 3,304 |
| `junk` | Aquarius daily horoscope | 6,504 excluded |

For a broad review of Nashik preparations, start with **`core` + `impact`**. That gives 73,340 rows in this snapshot. An impact match signals a possible connection. Read the article before attributing a project to the event.

### Reading an article

| Question | Fields to inspect |
|---|---|
| Who published it and when? | `source`, `author`, `published_iso`, `url` |
| What did the publisher write? | `headline`, `subheadline`, `body` |
| Why did it match? | `relevance`, `matched_keywords`, `names_event`, `event_terms` |
| Is it repeated coverage? | `dup_group` flags similar normalized headlines. The pipeline keeps these rows. |
| Can I read it in English? | `headline_en`, `subheadline_en`, `body_en` |
| Does the translation match the current source? | `translation_status`, `translation_source_matches`, `quality_flags`, `headline_translation_status` |

The classifier checks the headline and the first 4,000 body characters during relabeling. It distinguishes event references from ambiguous terms such as **कुंभ**, which can also refer to Aquarius. Use `relevance` for analysis. The older numeric `is_kumbh_related` tier cannot distinguish all five categories.

### Translation and quality

The standard pipeline reuses saved body translations. Some scrapers send headlines and subheadlines to Google Translate during collection. The dashboard never starts a paid SageMaker job.

- **`SOURCE_CHANGED`** means the saved translation used different source text. The October export flagged 18,483 usable rows for review.
- **`NEEDS_TRANSLATION`** in `headline_translation_status` identified 5,179 unresolved headlines.
- **`COMPLETED`** means processing finished. Verify quotations against the original text.
- **Use CSV for full text.** Excel's 32,767-character limit truncated 26 cells in the published workbook.

See the [handover notes](HANDOVER.md) for the dated validation results and translation history.

## Development

```text
news_analytics_scraper/
├── dashboard_app/src/      React components, themes and time estimates
├── dashboard/              Compiled assets served by Python
├── dashboard_server.py     Local HTTP endpoints and job control
├── run_pipeline.py         Collection, processing and export checks
├── scrapers/               Publisher-specific collectors
├── pipeline/               Merge, classification, translation and export
├── kumbh_terms.py          Shared Marathi and English relevance rules
├── paths.py                Local storage paths
├── context/                Research and annotation guides
├── data/                   Local databases, raw articles and published data
├── logs/                   Scraper logs and dashboard run history
└── outputs/runs/           Verified exports for each run
```


| Layer | Technology | Entry point |
|---|---|---|
| Dashboard | React 19, TypeScript, Tailwind CSS 4, Motion | [App.tsx](dashboard_app/src/App.tsx) |
| Build | Vite 6 and npm | [Vite configuration](dashboard_app/vite.config.ts) |
| Local server | Python HTTP server, threads and subprocesses | [dashboard_server.py](dashboard_server.py) |
| Collection | Requests, Beautiful Soup, lxml, SQLite | [Scrapers](scrapers/) |
| Processing | Python, SQLite, CSV, openpyxl | [Pipeline](pipeline/) |

### Edit the dashboard

Edit `dashboard_app/src/`. Vite replaces the generated `dashboard/` folder on each build. To test the compiled UI against the local Python server, run the following from the repository root.

```powershell
cd dashboard_app
npm ci
npm run build
cd ..
python dashboard_server.py
```

Open [127.0.0.1:8765](http://127.0.0.1:8765/). The Python server checks the request origin for actions. The Vite development preview can display data while command requests from its separate port are rejected.

### Run the tests

```powershell
python -m pytest -q test_kumbh_terms.py test_run_pipeline.py
```

The tests cover classifier decisions, duplicate URLs, live progress, failure handling and CSV/Excel exports. The pipeline test uses temporary databases and a stand-in scraper.

One regression test requires more than 1,000 event references. It skips automatically when the corpus is absent. If you built only the small sample, add `-k "not veto_never_destroys_genuine_coverage"` to the test command.

### Add a publisher

1. Check whether the publisher provides an API, sitemap, feed or topic archive. Respect its access rules and preserve delays and retry backoff.
2. Reuse [the WordPress collector](scrapers/wp_deep.py) where applicable. For custom sites, follow the [Lokmat scraper](scrapers/lokmat_kumbh_scraper.py) and use the shared classifier.
3. Register the SQLite source in [build_corpus.py](pipeline/build_corpus.py) and the collection job in [run_forward_refresh.py](pipeline/run_forward_refresh.py).
4. Add the display name and language in [scrapers.ts](dashboard_app/src/lib/scrapers.ts). Rebuild the frontend and verify the new publisher's rows.

Check that topic pages contain the requested topic and that article IDs are unique. Some sites return a generic listing with a successful HTTP response or reuse a section ID across many stories.

---

**Research guides** · [Taxonomy](context/Kumbh_Monitor_Taxonomy_v1.docx) · [Source registry](context/Kumbh_Source_Registry_Quick_Guide.docx) · [Annotation guide](context/kumbh_annotation_guide.docx) · [Frontend notices](dashboard_app/THIRD_PARTY_NOTICES.txt)
