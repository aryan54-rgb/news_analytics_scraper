"""Move the translation backlog to a SageMaker GPU and back.

  export   pending rows of translation_corpus.sqlite -> data/sagemaker/pending.jsonl,
           one line per article, and packs sagemaker_translate/ with
           translate_pipeline.py into sourcedir.tar.gz
  import   data/sagemaker/translated.jsonl -> COMPLETED rows, by article_id

Rows are not deduplicated on body_sha the way the local worker reuses wire
copy: articles sharing a body can carry different headlines, and only 84 of
31,940 pending rows shared one on 2026-10-16.

The local worker must be stopped while a cloud job owns the backlog, or the two
translate the same rows. Rows the job did not reach stay PENDING, so the local
worker can finish any remainder.
"""
import argparse
import datetime
import json
import sqlite3
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "state" / "translation_corpus.sqlite"
WORK = ROOT / "data" / "sagemaker"
JOB_DIR = Path(__file__).resolve().parent / "sagemaker_translate"
MODEL = "prajdabre/rotary-indictrans2-indic-en-dist-200M"


def export():
    WORK.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    # PROCESSING rows are leftovers of a killed local run, not live work.
    rows = con.execute("""
        SELECT article_id, headline_mr, headline_en, body_mr FROM translations
        WHERE translation_status IN ('PENDING', 'PROCESSING') ORDER BY rowid""").fetchall()
    with (WORK / "pending.jsonl").open("w", encoding="utf-8") as f:
        for aid, hl, hl_en, body in rows:
            f.write(json.dumps({"id": aid, "headline_mr": hl, "headline_en": hl_en,
                                "body_mr": body}, ensure_ascii=False) + "\n")
    print(f"{len(rows):,} pending articles -> {WORK / 'pending.jsonl'}")

    with tarfile.open(WORK / "sourcedir.tar.gz", "w:gz") as tar:
        for name in ("translate_job.py", "requirements.txt"):
            tar.add(JOB_DIR / name, arcname=name)
        tar.add(ROOT / "pipeline" / "translate_pipeline.py", arcname="translate_pipeline.py")
    print(f"job code -> {WORK / 'sourcedir.tar.gz'}")


def import_results(path):
    con = sqlite3.connect(DB, timeout=60)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    updated = 0
    with open(path, encoding="utf-8") as f, con:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            # A headline the corpus already had in English is kept, as locally.
            cur = con.execute("""
                UPDATE translations SET
                    headline_en = COALESCE(headline_en, ?), body_en = ?,
                    translation_status = 'COMPLETED', translation_model = ?,
                    quality_flags = ?, translated_at = ?, error_message = NULL
                WHERE article_id = ? AND translation_status IN ('PENDING', 'PROCESSING')""",
                (r["headline_en"], r["body_en"], f"{MODEL} (sagemaker)",
                 r["quality_flags"], now, r["id"]))
            updated += cur.rowcount
    left = con.execute("SELECT count(*) FROM translations WHERE translation_status != 'COMPLETED'").fetchone()[0]
    print(f"{updated:,} rows marked COMPLETED; {left:,} still not completed")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export")
    imp = sub.add_parser("import")
    imp.add_argument("path", nargs="?", default=str(WORK / "translated.jsonl"))
    a = ap.parse_args()
    export() if a.cmd == "export" else import_results(a.path)


if __name__ == "__main__":
    main()
