#!/usr/bin/env python3
"""Relabel the corpus with the one unified rule set, auditably.

The corpus was assembled by three scrapers whose `classify()` had drifted apart,
so `is_kumbh_related` is three different variables sharing a column name. This
recomputes it from `kumbh_terms` and prints an old-vs-new crosstab so every
change is inspectable.

Nothing is ever dropped: vetoed rows are labelled `junk` and kept, and rows
covering a rival host city are labelled `precedent` because how Prayagraj 2025
was run is planning input for Nashik 2027.

    python pipeline/relabel_corpus.py
    python pipeline/relabel_corpus.py --in kumbh_corpus.csv --out kumbh_corpus_relabeled.csv
    (--in/--out are names inside data/corpus/, not full paths)
"""

import argparse
import collections
import csv
import random
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding='utf-8')
except AttributeError:
    pass

# This file sits in pipeline/; kumbh_terms and paths live in the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kumbh_terms import classify, relevance  # noqa: E402
from paths import CORPUS  # noqa: E402

# 15 existing columns, plus the two this script adds. The schema is additive on
# purpose: downstream merge scripts read by column name, so appending is safe
# while reordering or renaming is not.
NEW_COLS = ["relevance", "dup_group"]

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def normalise_headline(h):
    """Loose key for near-duplicate detection: wire copy runs near-verbatim
    across publishers, and the same story gets re-published under a tweaked
    headline. Case, punctuation and whitespace are all noise here."""
    h = re.sub(r"[^\w\s]", " ", (h or "").lower())
    return re.sub(r"\s+", " ", h).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", default="kumbh_corpus.csv")
    ap.add_argument("--out", dest="dst", default="kumbh_corpus_relabeled.csv")
    a = ap.parse_args()

    src = CORPUS / a.src
    rows = list(csv.DictReader(open(src, encoding="utf-8-sig")))
    if not rows:
        print(f"no rows in {src}")
        return
    print(f"read {len(rows)} rows from {src.name}")

    # --- near-duplicate flagging (flag, never delete) ---
    groups = collections.defaultdict(list)
    for r in rows:
        key = normalise_headline(r.get("headline"))
        if key:
            groups[key].append(r)
    dup_id = 0
    dup_rows = 0
    for key, members in groups.items():
        if len(members) > 1:
            dup_id += 1
            for m in members:
                m["dup_group"] = f"d{dup_id:04d}"
            dup_rows += len(members)

    # --- relabel ---
    crosstab = collections.Counter()
    rel_counts = collections.Counter()
    for r in rows:
        head = r.get("headline", "")
        text = f"{head} {(r.get('body') or '')[:4000]}"
        # headline passed separately: surname/place traps are headline-only.
        _, tier, _ = classify(text, headline=head)
        rel = relevance(text, headline=head)
        old = (r.get("is_kumbh_related") or "").strip() or "?"
        crosstab[(old, str(tier))] += 1
        rel_counts[rel] += 1
        r["is_kumbh_related"] = tier
        r["relevance"] = rel
        r.setdefault("dup_group", "")

    fieldnames = list(rows[0].keys())
    for c in NEW_COLS:
        if c not in fieldnames:
            fieldnames.append(c)

    dst = CORPUS / a.dst
    with open(dst, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerows([{k: r.get(k, "") for k in fieldnames}])

    # --- audit ---
    olds = sorted({o for o, _ in crosstab})
    news = sorted({n for _, n in crosstab}, key=int)
    print(f"\ncrosstab  old is_kumbh_related (rows) x new tier (cols)")
    print("           " + "".join(f"{('t' + n):>9}" for n in news) + f"{'total':>9}")
    for o in olds:
        line = f"   old={o:<4}"
        tot = 0
        for n in news:
            c = crosstab[(o, n)]
            tot += c
            line += f"{c:>9}"
        print(line + f"{tot:>9}")
    print("   " + "-" * (8 + 9 * (len(news) + 1)))
    line = "   total   "
    for n in news:
        line += f"{sum(crosstab[(o, n)] for o in olds):>9}"
    print(line + f"{len(rows):>9}")

    changed = sum(c for (o, n), c in crosstab.items() if o != n)
    print(f"\n   rows whose label changed: {changed} of {len(rows)}")

    print("\n   relevance:")
    for k in ("core", "impact", "precedent", "weak", "junk"):
        print(f"     {k:<11}{rel_counts.get(k, 0):>7}")

    print(f"\n   near-duplicate groups: {dup_id} covering {dup_rows} rows (flagged, kept)")

    # The weak/junk boundary is the one worth eyeballing every run: weak means
    # "Nashik-anchored but marginal", junk means "not about this subject". If
    # unrelated stories start showing up in weak, the geo anchor is leaking.
    rng = random.Random(0)          # seeded: reruns are comparable
    for bucket in ("weak", "junk"):
        pool = [r for r in rows if r["relevance"] == bucket]
        print(f"\n   --- {bucket}: {len(pool)} rows, {min(20, len(pool))} sampled ---")
        for r in rng.sample(pool, min(20, len(pool))):
            print(f"     [{r.get('source','?')[:12]:<12}] {(r.get('headline') or '')[:66]}")

    print(f"\n>> {len(rows)} rows -> {dst.name}  ({len(fieldnames)} columns)")


if __name__ == "__main__":
    main()
