"""Forward sweep: bring every active source up to today.

Scraping stopped on 2026-10-17 with each source's newest article dated between
2026-10-06 and 2026-10-16. Every step starts at FORWARD_FROM, a few days before
the oldest of those, so a source that lagged its own publishing is not left
with a gap; the per-source seen tables make the overlap cheap.

Left out on purpose:
  mymahanagar  HTTP 403 in the live readiness check
  navarashtra  sitemaps cover only months (handover, rejected)
  toi_state    legacy v2 TOI scraper, superseded by timesofindia_state

Stops after build_corpus + relabel_corpus. export_datasets is NOT run: it
would overwrite data/datasets/, which now holds the published translated
exports (see HANDOVER.md). Re-publish through refresh_translated_exports.py.
"""
import argparse
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
TODAY = datetime.date.today().isoformat()
STAMP = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
RUN = ROOT / "logs" / f"forward_refresh_{TODAY}"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
if not PYTHON.exists():
    PYTHON = Path(sys.executable)
STATE = ROOT / "data" / "state"
CORPUS = ROOT / "data" / "corpus"

FORWARD_FROM = "2026-10-01"
WINDOW = ["--start", FORWARD_FROM, "--end", TODAY]

# Independent hosts, each with its own state file: safe to run concurrently.
PARALLEL = {
    **{site: ["scrapers/esakal_scraper.py", "--site", site, *WINDOW]
       for site in ("esakal", "pudhari", "saamtv", "sarkarnama")},
    **{site: ["scrapers/news_sites_scraper.py", "--site", site, *WINDOW]
       for site in ("mt", "mt_archive", "news18marathi", "news18", "lokmattimes",
                    "abpmajha", "hindustantimes", "tv9marathi")},
    "timesofindia": ["scrapers/timesofindia_kumbh_scraper.py", "--mode", "sitemap", "--mode", "topics", *WINDOW],
    "indianexpress": ["scrapers/indianexpress_kumbh_scraper.py", "--mode", "both", *WINDOW],
    "lokmat": ["scrapers/lokmat_kumbh_scraper.py", "--mode", "topics", "--mode", "sections", "--mode", "rss", *WINDOW],
    "gnews": ["scrapers/gnews_slicer.py", "--all", *WINDOW],
    "web": ["scrapers/web_collector.py", "--mode", "wpcom", "--mode", "medium", "--mode", "rss", "--mode", "gdelt", *WINDOW],
    "deshdoot": ["scrapers/wp_deep.py", "https://www.deshdoot.com", "--name", "deshdoot", *WINDOW,
                 "--db", "data/state/multi_state.sqlite", "--out", "data/raw/multi_news.csv"],
    "punekarnews": ["scrapers/wp_deep.py", "https://www.punekarnews.in", "--name", "punekarnews", *WINDOW,
                    "--db", "data/state/punekarnews_state.sqlite", "--out", "data/raw/kumbh_punekarnews_raw.csv"],
    # Open WP REST APIs found 2026-12-18 probing potential_publishers.md candidates.
    **{name: ["scrapers/wp_deep.py", base, "--name", name, *WINDOW,
              "--db", f"data/state/{name}_state.sqlite", "--out", f"data/raw/kumbh_{name}_raw.csv"]
       for name, base in (("punemirror", "https://www.punemirror.com"),
                          ("urbanacres", "https://urbanacres.in"),
                          ("epunyanagari", "https://epunyanagari.com"))},
}

# These share kumbh_wp.sqlite and its CSV export, so they run one after another.
WORDPRESS_SHARED = ("loksatta", "saamana", "mahaenews", "dainikprabhat")


def counts():
    result = {}
    for path in sorted(STATE.glob("*.sqlite")):
        if path.stem.startswith("translation"):
            continue
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as con:
            result[path.stem] = con.execute("SELECT count(*) FROM articles").fetchone()[0]
    return result


def run(name, arguments):
    print(f"START {name} {datetime.datetime.now().isoformat()}", flush=True)
    stop = RUN / "stop.request"
    with (RUN / f"{name}.log").open("w", encoding="utf-8") as log:
        code = 130
        if not stop.exists():
            with subprocess.Popen([str(PYTHON), "-u", *arguments], cwd=ROOT,
                                  stdout=log, stderr=subprocess.STDOUT) as proc:
                while True:
                    try:
                        code = proc.wait(timeout=1)
                        break
                    except subprocess.TimeoutExpired:
                        if stop.exists():
                            proc.terminate()
                            break
    print(f"END {name} exit={code} {datetime.datetime.now().isoformat()}", flush=True)
    return {"name": name, "exit_code": code}


def wordpress():
    return [run(source, ["scrapers/wp_deep.py", f"https://www.{source}.com", "--name", source, *WINDOW,
                         "--db", "data/state/kumbh_wp.sqlite", "--out", "data/raw/kumbh_wp.csv"])
            for source in WORDPRESS_SHARED]


ENGLISH = ("timesofindia", "indianexpress", "hindustantimes", "news18", "lokmattimes",
           "punekarnews", "punemirror", "urbanacres", "gnews", "web")


def main():
    global RUN, PARALLEL, WORDPRESS_SHARED
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="+", metavar="SOURCE",
                    help="run just these sources ('english' expands to the English outlets)")
    ap.add_argument("--tag", help="suffix for the log directory, so a partial run keeps its own logs")
    ap.add_argument("--collect-only", action="store_true", help="Leave corpus generation to the caller")
    a = ap.parse_args()
    if a.only:
        wanted = {s for name in a.only for s in (ENGLISH if name == "english" else (name,))}
        unknown = wanted - set(PARALLEL) - set(WORDPRESS_SHARED)
        if unknown:
            ap.error(f"unknown source(s): {', '.join(sorted(unknown))}")
        PARALLEL = {k: v for k, v in PARALLEL.items() if k in wanted}
        WORDPRESS_SHARED = tuple(s for s in WORDPRESS_SHARED if s in wanted)
    if a.tag:
        RUN = RUN.with_name(f"{RUN.name}_{a.tag}")

    RUN.mkdir(parents=True, exist_ok=True)
    os.environ["PYTHONIOENCODING"] = "utf-8"
    os.environ["PYTHONUNBUFFERED"] = "1"
    report = {"started": datetime.datetime.now().isoformat(), "window": [FORWARD_FROM, TODAY],
              "before": counts()}

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(PARALLEL) + 1) as pool:
        futures = [pool.submit(run, n, a) for n, a in PARALLEL.items()]
        wp = pool.submit(wordpress)  # returns [] at once when no WordPress source is selected
        report["scraper_results"] = [f.result() for f in futures] + wp.result()
    report["after"] = counts()
    report["added"] = {k: v - report["before"].get(k, 0) for k, v in report["after"].items()}
    if a.collect_only:
        report["finished"] = datetime.datetime.now().isoformat()
        (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        failed = [r["name"] for r in report["scraper_results"] if r["exit_code"]]
        if failed:
            sys.exit(f"Failed sources: {', '.join(failed)}. Logs: {RUN}")
        return

    # The rebuild overwrites the raw corpus; keep the 2026-10-17 copy.
    backup = ROOT / "data" / "archive" / f"before_forward_refresh_{STAMP}"
    backup.mkdir(parents=True, exist_ok=True)
    for name in ("kumbh_corpus.csv", "kumbh_corpus_relabeled.csv"):
        if (CORPUS / name).exists():
            shutil.copy2(CORPUS / name, backup / name)
    report["backup"] = str(backup)

    report["pipeline_results"] = []
    for name in ("build_corpus", "relabel_corpus"):
        result = run(name, [f"pipeline/{name}.py"])
        report["pipeline_results"].append(result)
        if result["exit_code"]:
            break
    report["finished"] = datetime.datetime.now().isoformat()
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
