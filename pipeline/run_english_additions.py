"""Sweep the English sources added on 2026-10-15 back to their archive floors.

Runs beside run_resume_refresh.py, which was already going when these were
added. Each has its own state file, so nothing contends for a lock, and the
resume run's build_corpus step -- many hours off, behind esakal's backfill --
reads these state files as they stand by then.

Floors probed live on 2026-10-15:
  news18        English daily sitemaps answer back to 2014
  lokmattimes   Nashik desk paginates back to about 2022; dates do not prune it
  punekarnews   WordPress; /wp-json search finds 1,931 posts for "nashik"
"""
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
TODAY = datetime.date.today().isoformat()
RUN = ROOT / "logs" / f"english_additions_{TODAY}"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"

JOBS = {
    "news18": ["scrapers/news_sites_scraper.py", "--site", "news18",
               "--start", "2014-01-01", "--end", TODAY],
    "lokmattimes": ["scrapers/news_sites_scraper.py", "--site", "lokmattimes",
                    "--start", "2014-01-01", "--end", TODAY],
    "punekarnews": ["scrapers/wp_deep.py", "https://www.punekarnews.in", "--name", "punekarnews",
                    "--start", "2014-01-01", "--end", TODAY,
                    "--db", "data/state/punekarnews_state.sqlite",
                    "--out", "data/raw/kumbh_punekarnews_raw.csv"],
}


def run(name, arguments):
    print(f"START {name} {datetime.datetime.now().isoformat()}", flush=True)
    with (RUN / f"{name}.log").open("w", encoding="utf-8") as log:
        code = subprocess.call([str(PYTHON), "-u", *arguments], cwd=ROOT,
                               stdout=log, stderr=subprocess.STDOUT)
    print(f"END {name} exit={code} {datetime.datetime.now().isoformat()}", flush=True)
    return {"name": name, "exit_code": code}


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    os.environ["PYTHONIOENCODING"] = "utf-8"
    os.environ["PYTHONUNBUFFERED"] = "1"
    report = {"started": datetime.datetime.now().isoformat()}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(JOBS)) as pool:
        futures = [pool.submit(run, name, args) for name, args in JOBS.items()]
        report["results"] = [f.result() for f in futures]
    report["finished"] = datetime.datetime.now().isoformat()
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
