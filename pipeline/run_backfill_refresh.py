"""Backfill Marathi sources to their archive floor, top up English, then translate.

Every Marathi source stopped at 2022, so the 2015 Simhastha and its run-up
exist only in English. Floors were probed live on 2026-10-14:
  - esakal daily sitemaps 404 before 2016-09; 2016-10 has them.
  - loksatta's WP API answers for 2015 (~1,700 Nashik hits a year).
  - mahaenews returns nothing for 2015 but does for 2019; deshdoot 429'd.
Starting the WP outlets at 2014 is safe: an empty year costs one API probe.

Translation runs last on a snapshot of the rebuilt corpus, so it picks up
every new Marathi row; translate_pipeline.py skips what is already done.
"""
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess

ROOT = Path(__file__).resolve().parent.parent
TODAY = datetime.date.today().isoformat()
RUN = ROOT / "logs" / f"backfill_refresh_{TODAY}"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
GPU_PYTHON = ROOT / ".venv_gpu" / "Scripts" / "python.exe"
# The last refresh ended 2026-10-09 (Marathi) / 2026-10-10 (English).
FORWARD_FROM = "2026-10-09"
STATES = ("esakal_state", "lokmat_state", "multi_state", "kumbh_wp",
          "timesofindia_state", "indianexpress_state", "gnews_state")


def counts():
    result = {}
    for name in STATES:
        path = ROOT / "data" / "state" / f"{name}.sqlite"
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as con:
            result[name] = con.execute("SELECT count(*) FROM articles").fetchone()[0]
    return result


def run(name, arguments, python=PYTHON):
    print(f"START {name} {datetime.datetime.now().isoformat()}", flush=True)
    with (RUN / f"{name}.log").open("w", encoding="utf-8") as log:
        code = subprocess.call([str(python), "-u", *arguments], cwd=ROOT,
                               stdout=log, stderr=subprocess.STDOUT)
    print(f"END {name} exit={code} {datetime.datetime.now().isoformat()}", flush=True)
    return {"name": name, "exit_code": code}


def esakal():
    # Newest days first, so a crash mid-backfill still leaves the corpus current.
    return [run("esakal_forward", ["scrapers/esakal_scraper.py", "--start", FORWARD_FROM, "--end", TODAY]),
            run("esakal_backfill", ["scrapers/esakal_scraper.py", "--start", "2016-09-01", "--end", "2021-12-31"])]


def wordpress():
    results = []
    # Sequential: these outlets share a state database and CSV export.
    for source in ("loksatta", "saamana", "mahaenews", "deshdoot"):
        separate = source == "deshdoot"
        results.append(run(source, [
            "scrapers/wp_deep.py", f"https://www.{source}.com", "--name", source,
            "--start", "2014-01-01", "--end", TODAY,
            "--db", f"data/state/{'multi_state' if separate else 'kumbh_wp'}.sqlite",
            "--out", f"data/raw/{'multi_news' if separate else 'kumbh_wp'}.csv",
        ]))
    return results


def english():
    jobs = [
        ("timesofindia", ["scrapers/timesofindia_kumbh_scraper.py", "--mode", "sitemap", "--mode", "topics", "--start", "2026-10-10", "--end", TODAY]),
        ("indianexpress", ["scrapers/indianexpress_kumbh_scraper.py", "--mode", "both", "--start", "2026-10-10", "--end", TODAY]),
        # gnews has only ever been run from 2022; its 2014-2021 windows are unswept.
        ("gnews", ["scrapers/gnews_slicer.py", "--all", "--start", "2014-01-01", "--end", TODAY]),
    ]
    return [run(name, args) for name, args in jobs]


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    os.environ["PYTHONIOENCODING"] = "utf-8"
    os.environ["PYTHONUNBUFFERED"] = "1"
    report = {"started": datetime.datetime.now().isoformat(), "before": counts(),
              "skipped": {"mymahanagar": "HTTP 403 in live readiness check",
                          "navarashtra": "Known broken API filters",
                          "pudhari": "No supported full-body scraper in this project"}}
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(esakal),
            pool.submit(wordpress),
            pool.submit(english),
            pool.submit(run, "lokmat", ["scrapers/lokmat_kumbh_scraper.py", "--mode", "topics", "--mode", "sections", "--mode", "rss", "--start", "2014-01-01", "--end", TODAY]),
        ]
        for future in concurrent.futures.as_completed(futures):
            value = future.result()
            results.extend(value if isinstance(value, list) else [value])
    report.update(after=counts(), scraper_results=results)
    report["added"] = {name: report["after"][name] - n for name, n in report["before"].items()}
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    report["pipeline_results"] = []
    for name in ("build_corpus", "relabel_corpus", "export_datasets"):
        result = run(name, [f"pipeline/{name}.py"])
        report["pipeline_results"].append(result)
        if result["exit_code"]:
            break
    else:
        # Rebuilding the live corpus later cannot alter this translation input.
        snapshot = RUN / "marathi_translation_input.csv"
        shutil.copy2(ROOT / "data" / "corpus" / "kumbh_corpus_relabeled.csv", snapshot)
        report["translation"] = run("translation", [
            "pipeline/translate_pipeline.py", "--device", "cuda", "--batch-size", "16",
            "--corpus", str(snapshot),
        ], GPU_PYTHON)
    report["finished"] = datetime.datetime.now().isoformat()
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
