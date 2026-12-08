"""Translate the completed Marathi snapshot while refreshing English sources."""
import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "logs" / "overnight_refresh_2026-10-10"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
GPU_PYTHON = ROOT / ".venv_gpu" / "Scripts" / "python.exe"


def run(name, arguments, python=PYTHON):
    print(f"START {name} {datetime.datetime.now().isoformat()}", flush=True)
    with (RUN / f"{name}.log").open("w", encoding="utf-8") as log:
        code = subprocess.call([str(python), "-u", *arguments], cwd=ROOT,
                               stdout=log, stderr=subprocess.STDOUT)
    print(f"END {name} exit={code}", flush=True)
    return {"name": name, "exit_code": code}


def english():
    jobs = [
        ("timesofindia", ["scrapers/timesofindia_kumbh_scraper.py", "--mode", "sitemap", "--mode", "topics", "--start", "2026-08-13", "--end", "2026-10-10"]),
        ("indianexpress", ["scrapers/indianexpress_kumbh_scraper.py", "--mode", "both", "--start", "2026-09-01", "--end", "2026-10-10"]),
        ("gnews", ["scrapers/gnews_slicer.py", "--all", "--start", "2026-09-01", "--end", "2026-10-10"]),
    ]
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(run, name, args) for name, args in jobs]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
    for name in ("build_corpus", "relabel_corpus", "export_datasets"):
        result = run(name, [f"pipeline/{name}.py"])
        results.append(result)
        if result["exit_code"]:
            break
    (RUN / "english_report.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    os.environ["PYTHONIOENCODING"] = "utf-8"
    os.environ["PYTHONUNBUFFERED"] = "1"
    # Rebuilding the live corpus cannot alter this translation input.
    snapshot = RUN / "marathi_translation_input.csv"
    shutil.copy2(ROOT / "data" / "corpus" / "kumbh_corpus_relabeled.csv", snapshot)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        translation = pool.submit(run, "translation", [
            "pipeline/translate_pipeline.py", "--device", "cuda", "--batch-size", "16",
            "--corpus", str(snapshot),
        ], GPU_PYTHON)
        collection = pool.submit(english)
        results = {"translation": translation.result(), "english": collection.result(),
                   "finished": datetime.datetime.now().isoformat()}
    (RUN / "report.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
