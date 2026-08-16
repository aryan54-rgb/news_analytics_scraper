"""Where everything lives, now that code and data sit in separate trees.

Every script resolves data paths through this module rather than relative to
its own file. That is not tidiness for its own sake: `scrapers/` and
`pipeline/` are one level below the project root, so the `HERE = Path(__file__)
.parent` idiom these scripts used to share now points at a code directory with
no data in it. Importing from one place also means a future move needs one edit
here, not a hunt through twelve files.

Scripts are run directly (`python scrapers/wp_deep.py ...`), not as a package,
so each one puts the project root on sys.path before importing this -- the same
reason and the same two lines as the `kumbh_terms` import beside it.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent

DATA = ROOT / "data"
STATE = DATA / "state"        # scraper resume state, one sqlite per collector
RAW = DATA / "raw"            # what a scraper writes, before any merging
CORPUS = DATA / "corpus"      # merged across every scraper
DATASETS = DATA / "datasets"  # published: one CSV per publisher, plus the xlsx
ARCHIVE = DATA / "archive"    # superseded splits and .bak files, kept not deleted
LOGS = ROOT / "logs"

# Created on import so a fresh clone, or a scraper run before any pipeline run,
# does not fail on a missing directory.
for _d in (STATE, RAW, CORPUS, DATASETS, LOGS):
    _d.mkdir(parents=True, exist_ok=True)
