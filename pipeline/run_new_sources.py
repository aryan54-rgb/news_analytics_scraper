"""Sweep the eSakal-CMS sites added on 2026-10-14 back to their archive floors.

Runs beside run_backfill_refresh.py rather than inside it: that run was
already going when these sites were added. Each site has its own state file,
so the two sweeps do not contend for a lock. No corpus rebuild here -- the
backfill run's build_corpus step reads these state files as they stand, and
a later rebuild picks up whatever arrives after it.
"""
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
TODAY = datetime.date.today().isoformat()
RUN = ROOT / "logs" / f"new_sources_{TODAY}"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
# Floors from esakal_scraper.SITES; earlier days 404, which costs one request.
SWEEPS = {"pudhari": "2017-11-01", "saamtv": "2018-01-01"}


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
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(SWEEPS)) as pool:
        futures = [pool.submit(run, site, ["scrapers/esakal_scraper.py", "--site", site,
                                           "--start", start, "--end", TODAY])
                   for site, start in SWEEPS.items()]
        report["results"] = [f.result() for f in futures]
    report["finished"] = datetime.datetime.now().isoformat()
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
