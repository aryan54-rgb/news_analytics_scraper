"""Run a resumable Marathi refresh and rebuild exports after collection."""
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "logs" / "marathi_refresh_2026-10-09"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
END = "2026-10-09"


def counts():
    result = {}
    for name in ("esakal_state.sqlite", "lokmat_state.sqlite", "multi_state.sqlite", "kumbh_wp.sqlite"):
        path = ROOT / "data" / "state" / name
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as con:
            result[name] = con.execute("SELECT count(*) FROM articles").fetchone()[0]
    return result


def run(name, arguments):
    print(f"START {name} {datetime.datetime.now().isoformat()}", flush=True)
    with (RUN / f"{name}.log").open("w", encoding="utf-8") as log:
        code = subprocess.call([str(PYTHON), "-u", *arguments], cwd=ROOT,
                               stdout=log, stderr=subprocess.STDOUT)
    print(f"END {name} exit={code}", flush=True)
    return {"name": name, "exit_code": code}


def wordpress():
    results = []
    # Sequential: these outlets share a state database and CSV export.
    for source in ("loksatta", "saamana", "mahaenews", "deshdoot"):
        separate = source == "deshdoot"
        results.append(run(source, [
            "scrapers/wp_deep.py", f"https://www.{source}.com", "--name", source,
            "--start", "2026-08-14", "--end", END,
            "--db", f"data/state/{'multi_state' if separate else 'kumbh_wp'}.sqlite",
            "--out", f"data/raw/{'multi_news' if separate else 'kumbh_wp'}.csv",
        ]))
    return results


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
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [
            pool.submit(wordpress),
            pool.submit(run, "esakal", ["scrapers/esakal_scraper.py", "--start", "2026-09-02", "--end", END]),
            pool.submit(run, "lokmat", ["scrapers/lokmat_kumbh_scraper.py", "--mode", "topics", "--mode", "sections", "--mode", "rss", "--start", "2026-08-14", "--end", END]),
        ]
        for future in concurrent.futures.as_completed(futures):
            value = future.result()
            results.extend(value if isinstance(value, list) else [value])
    report.update(after=counts(), scraper_results=results)
    report["added"] = {name: report["after"][name] - count for name, count in report["before"].items()}
    report["pipeline_results"] = []
    for name in ("build_corpus", "relabel_corpus", "export_datasets"):
        result = run(name, [f"pipeline/{name}.py"])
        report["pipeline_results"].append(result)
        if result["exit_code"]:
            break
    report["finished"] = datetime.datetime.now().isoformat()
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
