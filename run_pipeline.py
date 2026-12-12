"""Run collection (optional), processing, translation reuse and verified export."""
import argparse
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def verify(folder, report):
    from openpyxl import load_workbook

    csv.field_size_limit(10**9)
    files = list(folder.glob("*.csv"))
    urls = set()
    for path in files:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                url = row["url"].strip()
                if not url or url in urls or row["relevance"] == "junk":
                    raise ValueError(f"Invalid or duplicate article in {path.name}")
                urls.add(url)
    if not urls or len(urls) != report["usable_rows"] or len(files) != report["source_count"]:
        raise ValueError("CSV totals do not match the translation report")
    book = load_workbook(folder / "kumbh_articles.xlsx", read_only=True)
    try:
        if book.sheetnames[0] != "Summary" or sum(s.max_row - 1 for s in book.worksheets[1:]) != len(urls):
            raise ValueError("Workbook totals do not match CSV files")
    finally:
        book.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Collect new articles before rebuilding")
    parser.add_argument("--only", nargs="+", help="Restrict collection, e.g. --refresh --only lokmat")
    args = parser.parse_args()
    if args.only and not args.refresh:
        parser.error("--only requires --refresh")
    if not (ROOT / "data/state/translation_corpus.sqlite").is_file():
        sys.exit("Missing data/state/translation_corpus.sqlite. Restore the translation database first.")
    import openpyxl  # Check before starting a long collection run.

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    output = ROOT / "outputs" / "runs" / stamp
    output.parent.mkdir(parents=True, exist_ok=True)
    log = ROOT / "logs" / f"pipeline_{stamp}.log"
    log.parent.mkdir(exist_ok=True)
    print("Progress log:", log, flush=True)

    def run(title, script, *arguments):
        print(title, flush=True)
        with log.open("a", encoding="utf-8") as stream:
            print(title, file=stream, flush=True)
            subprocess.run([sys.executable, "-u", f"pipeline/{script}.py", *arguments],
                           cwd=ROOT, env=dict(os.environ, PYTHONIOENCODING="utf-8"),
                           stdout=stream, stderr=subprocess.STDOUT, check=True)

    if args.refresh:
        run("Collecting news. This can take hours.", "run_forward_refresh", "--collect-only",
            "--tag", stamp, *(["--only", *args.only] if args.only else []))
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        raw = work / "kumbh_corpus.csv"
        labels = work / "kumbh_corpus_relabeled.csv"
        merged = work / "kumbh_corpus_translated.csv"
        datasets = work / "datasets"
        run("1/5  Cleaning and combining saved articles", "build_corpus", "--out", raw)
        run("2/5  Classifying articles", "relabel_corpus", "--in", raw, "--out", labels)
        run("3/5  Joining saved translations and writing CSVs", "refresh_translated_exports", "--isolated", work)
        report = json.loads((work / "report.json").read_text(encoding="utf-8"))
        run("4/5  Building Excel workbook", "make_xlsx", "--in", merged,
            "--out", datasets / "kumbh_articles.xlsx")
        print("5/5  Checking URLs and comparing CSV and workbook totals", flush=True)
        verify(datasets, report)
        (work / "report.json").rename(datasets / "report.json")
        datasets.rename(output)
    print(f"Done. {report['usable_rows']:,} articles across {report['source_count']} publishers.")
    print("Body translation status:", report["usable_translation_statuses"])
    print("Headlines needing translation:", report["usable_headlines_unresolved"])
    print("Results:", output)
    if os.name == "nt" and sys.stdout.isatty():
        os.startfile(output)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Pipeline stopped. {exc}\nCheck the progress log above.")
