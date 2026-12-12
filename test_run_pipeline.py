"""Offline integration test. Run with the project Python environment."""
import csv
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import time
from unittest.mock import patch
import dashboard_server as dashboard

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent


class PipelineTest(unittest.TestCase):
    def test_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for name in ["paths.py", "kumbh_terms.py", "run_pipeline.py"]:
                shutil.copy(ROOT / name, home)
            shutil.copytree(ROOT / "pipeline", home / "pipeline", ignore=shutil.ignore_patterns("__pycache__"))
            state = home / "data/state"
            state.mkdir(parents=True)
            with sqlite3.connect(state / "lokmat_state.sqlite") as db:
                db.execute("CREATE TABLE articles(payload TEXT)")
                for url, body in [("a", "Nashik Kumbh Mela"), ("a", "duplicate"),
                                  ("b", "Aquarius horoscope"), ("c", "नाशिक कुंभमेळा")]:
                    row = dict(url=url, source="lokmat", headline=body, body=body, published=12)
                    db.execute("INSERT INTO articles VALUES (?)", (json.dumps(row),))
            db.close()
            with sqlite3.connect(state / "translation_corpus.sqlite") as db:
                db.execute("""CREATE TABLE translations(url, headline_en, body_mr, body_en,
                            translation_status, quality_flags, translation_model, translated_at)""")
            db.close()
            # Replace network collection with a local stand-in.
            (home / "scrapers").mkdir()
            fake = home / "scrapers/lokmat_kumbh_scraper.py"
            fake.write_text("raise SystemExit(1)")
            command = [sys.executable, "run_pipeline.py", "--refresh", "--only", "lokmat"]
            failure = subprocess.run(command, cwd=home, capture_output=True)
            self.assertNotEqual(failure.returncode, 0)
            self.assertFalse(list((home / "outputs/runs").iterdir()))
            fake.write_text("import time\nprint('PROGRESS 3/10 days')\ntime.sleep(1)")
            logs = home / "logs"
            history = logs / "dashboard"
            history.mkdir()
            with patch.multiple(dashboard, ROOT=home, LOGS=logs, HISTORY=history,
                                current=None, BASE={k: [] for k in dashboard.SOURCES}, create=True):
                request = dict(action="refresh", selected=["lokmat"])
                with dashboard.LOCK:
                    dashboard.action(request)
                    with self.assertRaises(ValueError):
                        dashboard.action(request)
                progress = []
                for _ in range(300):
                    with dashboard.LOCK:
                        snapshot = dashboard.snapshot()
                    run = snapshot["run"]
                    progress.append(run["jobs"].get("lokmat", {}).get("done"))
                    if run["state"] != "Running":
                        break
                    time.sleep(.1)
                self.assertEqual(run["state"], "Complete", run)
                self.assertIn(3, progress)
                self.assertEqual(run["jobs"]["lokmat"]["code"], 0)
                self.assertGreater(snapshot["sources"]["lokmat"]["seconds"], 0)
                self.assertEqual(len(snapshot["history"]), 1)
            for args in [command[:2]]:
                result = subprocess.run(args, cwd=home, capture_output=True)
                logs = [p.read_text(encoding="utf8") for p in (home / "logs").glob("*.log")]
                self.assertEqual(result.returncode, 0, (result.stderr, logs))
            runs = list((home / "outputs/runs").iterdir())
            self.assertEqual(len(runs), 2)
            for out in runs:
                with (out / "kumbh_lokmat.csv").open(encoding="utf-8-sig") as f:
                    self.assertEqual({r["url"]: r["translation_status"] for r in csv.DictReader(f)},
                                     {"a": "NOT_REQUIRED", "c": "MISSING"})
                book = load_workbook(out / "kumbh_articles.xlsx")
                self.assertEqual(book["lokmat"].max_row, 3)
                book.close()
            self.assertFalse(list((home / "data/datasets").iterdir()))


if __name__ == "__main__":
    unittest.main()
