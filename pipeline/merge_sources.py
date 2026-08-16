#!/usr/bin/env python3
"""
merge_sources.py — fold the TOI scrape into your existing Pudhari CSV.

    python merge_sources.py pudhari_kumbh_labeled_v2.csv toi_kumbh.csv -o kumbh_master.csv

Normalises the `published` column to both epoch-millis and ISO date, tags each
row with its source, and drops exact-URL duplicates.
"""
import argparse
import pandas as pd

COLS = ["source", "headline", "subheadline", "url", "published", "published_iso",
        "date", "author", "story_id", "content_id", "body", "is_kumbh_related"]


def load(path, source_hint):
    df = pd.read_csv(path, encoding="utf-8", on_bad_lines="skip")
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")]
    if "source" not in df.columns:
        df["source"] = source_hint
    for c in COLS:
        if c not in df.columns:
            df[c] = ""
    # published -> epoch ms (numeric) and ISO date
    ms = pd.to_numeric(df["published"], errors="coerce")
    dt = pd.to_datetime(ms, unit="ms", errors="coerce")
    fallback = pd.to_datetime(df["published_iso"], errors="coerce", utc=True, format="mixed")
    dt = dt.fillna(fallback.dt.tz_localize(None) if hasattr(fallback, "dt") else fallback)
    df["date"] = dt.dt.strftime("%Y-%m-%d")
    df["published"] = ms
    return df[COLS]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("-o", "--out", default="kumbh_master.csv")
    a = ap.parse_args()

    frames = []
    for p in a.inputs:
        hint = "pudhari" if "pudhari" in p.lower() else ("timesofindia" if "toi" in p.lower() else p)
        d = load(p, hint)
        print(f"{p:45s} {len(d):>6} rows")
        frames.append(d)

    m = pd.concat(frames, ignore_index=True)
    before = len(m)
    m = m.drop_duplicates(subset=["url"]).sort_values("published", ascending=False)
    m.to_csv(a.out, index=False, encoding="utf-8-sig")
    print(f"\nmerged {before} -> {len(m)} unique rows -> {a.out}")
    print(m.groupby("source").size().to_string())
    print("\nwith body text:", (m["body"].astype(str).str.len() > 200).sum())


if __name__ == "__main__":
    main()
