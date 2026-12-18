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

    def test_article_counts_and_routes(self):
        import urllib.request

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            state = home / "data/state"
            logs = home / "logs"
            history = logs / "dashboard"
            dist = home / "dashboard"
            state.mkdir(parents=True)
            history.mkdir(parents=True)
            dist.mkdir(parents=True)
            (dist / "index.html").write_text("<html><body>Kumbh Monitor</body></html>", encoding="utf-8")

            for db_path, rows in [
                (state / "esakal_state.sqlite", [("https://esakal.com/1", '{"source":"esakal"}'),
                                                 ("https://esakal.com/2", '{"source":"esakal"}')]),
                (state / "kumbh_wp.sqlite", [("https://loksatta.com/1", '{"source":"loksatta"}'),
                                             ("https://saamana.com/1", '{"source":"saamana"}'),
                                             ("https://saamana.com/2", '{"source":"saamana"}')]),
                (state / "mt_state.sqlite", [("https://mt.com/1", '{"source":"mt"}')]),
                (state / "mt_archive_state.sqlite", [("https://mt.com/1", '{"source":"mt"}'),
                                                     ("https://mt.com/2", '{"source":"mt"}')]),
                (state / "gnews_state.sqlite", [("https://gnews/1", '{"source":"gnews_ani_news"}')]),
            ]:
                db = sqlite3.connect(db_path)
                try:
                    db.execute("CREATE TABLE articles(url TEXT, payload TEXT)")
                    db.executemany("INSERT INTO articles VALUES (?, ?)", rows)
                    db.commit()
                finally:
                    db.close()

            sweep_dir = logs / "forward_refresh_2026-12-18_20261218-100000-000000"
            sweep_dir.mkdir(parents=True)
            (sweep_dir / "esakal.log").write_text("Sweep complete! Collected 2 new articles.\n", encoding="utf-8")
            (sweep_dir / "loksatta.log").write_text("   new this run: 1   (kept 1)\n", encoding="utf-8")
            (sweep_dir / "mt.log").write_text("Sweep complete! Collected 1 new articles.\n", encoding="utf-8")
            (sweep_dir / "mt_archive.log").write_text("Sweep complete! Collected 2 new articles.\n", encoding="utf-8")
            (sweep_dir / "gnews.log").write_text("Google News sweep finished! Collected 1 new articles.\n", encoding="utf-8")
            (history / "1.json").write_text(
                json.dumps({
                    "start": 100.0,
                    "end": 110.0,
                    "state": "Complete",
                    "selected": ["esakal", "loksatta", "mt", "mt_archive", "gnews"],
                    "folder": sweep_dir.name,
                    "stamp": "20261218-100000-000000",
                    "jobs": {},
                    "messages": [],
                }),
                encoding="utf-8",
            )

            with patch.multiple(dashboard, ROOT=home, LOGS=logs, HISTORY=history,
                                current=None, BASE={k: [] for k in dashboard.SOURCES}, create=True):
                counts = dashboard.article_counts()
                by_src = {row["source"]: row for row in counts["publishers"]}
                self.assertEqual(counts["total"], 8)
                self.assertEqual(counts["primary_count"], 4)
                self.assertEqual(by_src["esakal"]["total"], 2)
                self.assertEqual(by_src["esakal"]["added"], 2)
                self.assertEqual(by_src["loksatta"]["total"], 1)
                self.assertEqual(by_src["loksatta"]["added"], 1)
                self.assertEqual(by_src["saamana"]["total"], 2)
                self.assertEqual(by_src["mt"]["total"], 2)  # URL deduplicated across mt_state and mt_archive_state
                self.assertEqual(by_src["mt"]["added"], 3)
                self.assertEqual(by_src["gnews_ani_news"]["channel"], "gnews")
                self.assertEqual(counts["groups"]["gnews"]["added"], 1)
                self.assertEqual(counts["latest_sweep"]["added_total"], 7)

                server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Handler)
                port = server.server_address[1]
                import threading
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with patch.object(dashboard, "HOST", f"127.0.0.1:{port}"):
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/articles") as resp:
                            self.assertEqual(resp.status, 200)
                            self.assertIn("Kumbh Monitor", resp.read().decode("utf-8"))
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/article-counts") as resp:
                            self.assertEqual(resp.status, 200)
                            payload = json.loads(resp.read().decode("utf-8"))
                            self.assertEqual(payload["total"], 8)
                finally:
                    server.shutdown()
                    server.server_close()


if __name__ == "__main__":
    unittest.main()
