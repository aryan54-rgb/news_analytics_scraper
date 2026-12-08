"""Finish the 2026-10-14 backfill and new-source sweeps, then rebuild and translate.

Both runs died together at 23:16 that night with eight scrapers mid-sweep, so
the corpus rebuild and translation in run_backfill_refresh.py never ran. Every
sweep walks newest-first and marks URLs seen before fetching, so each restarts
with --end at the last day its log reached; that day is redone, which costs
only the seen-check. Already finished and not repeated: hindustantimes,
lokmat_deep, and everything run_backfill_refresh.py logged an END for.

  esakal_backfill  reached 2021-05-28 (floor 2016-09-01)
  pudhari          reached 2026-04-07 (floor 2017-11-01)
  saamtv           reached 2025-02-20 (floor 2018-01-01)
  abpmajha         reached 2025-03-01 (floor 2023-01-01)
  news18marathi    reached 2024-10-21 (floor 2023-01-01)
  mt               reached 2024-03-21 -- pages a feed, not dates, so rerun whole
  gnews            died inside the last of its 11 queries
  deshdoot         never got past 429s on tag discovery; tried once more, last
"""
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent.parent
TODAY = datetime.date.today().isoformat()
RUN = ROOT / "logs" / f"resume_refresh_{TODAY}"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
GPU_PYTHON = ROOT / ".venv_gpu" / "Scripts" / "python.exe"

# Cut off again at ~06:13 on 2026-10-15; these are the second resume points.
# saamtv, abpmajha, news18marathi, mt and gnews finished before that.
ESAKAL_FAMILY = {  # site: (floor, last day reached)
    "esakal": ("2016-09-01", "2020-07-18"),
    "pudhari": ("2017-11-01", "2024-07-18"),
}
NEWS_SITES = {
    # mt_archive filters whole monthly shards, so July 2021 is redone.
    "mt_archive": ("2020-01-01", "2021-07-31"),
}


def run(name, arguments, python=PYTHON):
    print(f"START {name} {datetime.datetime.now().isoformat()}", flush=True)
    with (RUN / f"{name}.log").open("w", encoding="utf-8") as log:
        code = subprocess.call([str(python), "-u", *arguments], cwd=ROOT,
                               stdout=log, stderr=subprocess.STDOUT)
    print(f"END {name} exit={code} {datetime.datetime.now().isoformat()}", flush=True)
    return {"name": name, "exit_code": code}


def jobs():
    for site, (start, end) in ESAKAL_FAMILY.items():
        yield site, ["scrapers/esakal_scraper.py", "--site", site, "--start", start, "--end", end]
    for site, (start, end) in NEWS_SITES.items():
        yield site, ["scrapers/news_sites_scraper.py", "--site", site, "--start", start, "--end", end]


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    os.environ["PYTHONIOENCODING"] = "utf-8"
    os.environ["PYTHONUNBUFFERED"] = "1"
    report = {"started": datetime.datetime.now().isoformat()}

    # Each site has its own state file, so these do not contend for a lock.
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        futures = [pool.submit(run, name, args) for name, args in jobs()]
        report["scraper_results"] = [f.result() for f in futures]
    # deshdoot shares multi_state with nothing running now; run it alone so a
    # 429 storm cannot slow the others.
    report["scraper_results"].append(run("deshdoot", [
        "scrapers/wp_deep.py", "https://www.deshdoot.com", "--name", "deshdoot",
        "--start", "2014-01-01", "--end", TODAY,
        "--db", "data/state/multi_state.sqlite", "--out", "data/raw/multi_news.csv",
    ]))
    (RUN / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    report["pipeline_results"] = []
    for name in ("build_corpus", "relabel_corpus", "export_datasets"):
        result = run(name, [f"pipeline/{name}.py"])
        report["pipeline_results"].append(result)
        if result["exit_code"]:
            break
    else:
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
