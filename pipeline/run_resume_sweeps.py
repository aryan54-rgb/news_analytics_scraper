"""Second resume: finish what run_resume_refresh.py left when the PC went down.

That run and the English additions died around 06:13 on 2026-10-15 (the
machine rebooted at 10:11). Everything else in them had already logged an END
or "Sweep complete". Each --end is the last day or month the step's log
reached; the seen table makes the one repeated day cheap.

  esakal      reached 2020-07-18 (floor 2016-09-01)
  pudhari     reached 2024-07-18 (floor 2017-11-01)
  mt_archive  reached the 2021-July shard (floor 2020-01)
  deshdoot    never started; it was queued behind the other sweeps

Translation is left out on purpose: the user wants it after the 1 lakh goal.
"""
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
TODAY = datetime.date.today().isoformat()
RUN = ROOT / "logs" / f"resume_sweeps_{TODAY}"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"

STEPS = {
    "esakal": ["scrapers/esakal_scraper.py", "--site", "esakal", "--start", "2016-09-01", "--end", "2020-07-18"],
    "pudhari": ["scrapers/esakal_scraper.py", "--site", "pudhari", "--start", "2017-11-01", "--end", "2024-07-18"],
    "mt_archive": ["scrapers/news_sites_scraper.py", "--site", "mt_archive", "--start", "2020-01-01", "--end", "2021-07-31"],
    "deshdoot": ["scrapers/wp_deep.py", "https://www.deshdoot.com", "--name", "deshdoot",
                 "--start", "2014-01-01", "--end", TODAY,
                 "--db", "data/state/multi_state.sqlite", "--out", "data/raw/multi_news.csv"],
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
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(STEPS)) as pool:
        futures = [pool.submit(run, n, a) for n, a in STEPS.items()]
        report["scraper_results"] = [f.result() for f in futures]
    report["pipeline_results"] = []
    for name in ("build_corpus", "relabel_corpus", "export_datasets"):
        result = run(name, [f"pipeline/{name}.py"])
        report["pipeline_results"].append(result)
        if result["exit_code"]:
            break
    report["finished"] = datetime.datetime.now().isoformat()
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
