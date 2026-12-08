"""SageMaker training-job entry point: translate pending Marathi articles.

The local worker translates one article at a time, so each generate() call
carries a single article's handful of sentences and a GTX 1650 managed ~8
articles a minute. Here chunks from a block of articles are pooled, sorted by
length and batched together, which keeps a large GPU busy and wastes little on
padding. The model, chunking, generation settings and quality checks are the
ones in translate_pipeline.py, imported rather than copied, so a row
translated here is the same as one translated locally.

Input channel "articles": pending.jsonl, one object per article
    {"id", "headline_mr", "headline_en", "body_mr"}
Output: /opt/ml/checkpoints/translated.jsonl, one object per article
    {"id", "headline_en", "body_en", "quality_flags"}
The checkpoint directory is synced to S3 as it is written, so a Spot
interruption or crash resumes from the last finished block instead of zero.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

# In the container translate_pipeline.py is packed beside this file; in the
# repo it is one level up, which is what lets this run locally as a test.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from translate_pipeline import (  # noqa: E402
    DEVANAGARI,
    SENTENCE_SPLIT,
    IndicTransInferenceEngine,
    validate_translation,
)

INPUT = Path(os.environ.get("SM_CHANNEL_ARTICLES", "/opt/ml/input/data/articles")) / "pending.jsonl"
OUTPUT = Path(os.environ.get("TRANSLATE_OUT_DIR", "/opt/ml/checkpoints")) / "translated.jsonl"


def chunk_article(rec):
    """(chunks, plan) with the same paragraph and sentence split as
    translate_full_article, so reassembly yields the same layout."""
    chunks, plan = [], {"headline": None, "paras": []}
    hl = (rec.get("headline_mr") or "").strip()
    if (not rec.get("body_only") and hl
            and not rec.get("headline_en") and DEVANAGARI.search(hl)):
        plan["headline"] = len(chunks)
        chunks.append(hl)
    for para in (p.strip() for p in (rec.get("body_mr") or "").split("\n")):
        if not para:
            continue
        pieces = [para] if len(para) <= 400 else (
            [s.strip() for s in SENTENCE_SPLIT.split(para) if s.strip()] or [para])
        plan["paras"].append(list(range(len(chunks), len(chunks) + len(pieces))))
        chunks.extend(pieces)
    return chunks, plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--block-articles", type=int, default=400,
                    help="articles pooled per round; also the checkpoint grain")
    a, _ = ap.parse_known_args()

    done = set()
    if OUTPUT.exists():
        with OUTPUT.open(encoding="utf-8") as f:
            done = {json.loads(line)["id"] for line in f if line.strip()}
    records = []
    with INPUT.open(encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec["id"] not in done:
                records.append(rec)
    print(f"[JOB] {len(records):,} to translate, {len(done):,} already in checkpoint", flush=True)

    engine = IndicTransInferenceEngine(device="cuda", batch_size=a.batch_size)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    t0, finished = time.time(), 0

    for start in range(0, len(records), a.block_articles):
        block = records[start:start + a.block_articles]
        pool, plans = [], []
        for rec in block:
            chunks, plan = chunk_article(rec)
            plan = {"headline": None if plan["headline"] is None else plan["headline"] + len(pool),
                    "paras": [[c + len(pool) for c in p] for p in plan["paras"]]}
            plans.append(plan)
            pool.extend(chunks)

        # Longest first so the first batch shows any out-of-memory immediately.
        order = sorted(range(len(pool)), key=lambda k: -len(pool[k]))
        translated = [None] * len(pool)
        for out_idx, text in zip(order, engine.translate_batch_chunks([pool[k] for k in order])):
            translated[out_idx] = text

        with OUTPUT.open("a", encoding="utf-8") as f:
            for rec, plan in zip(block, plans):
                hl_en = (rec.get("headline_en") or
                         (translated[plan["headline"]] if plan["headline"] is not None
                          else (rec.get("headline_mr") or "").strip()))
                body_en = "\n\n".join(" ".join(translated[c] for c in p) for p in plan["paras"])
                f.write(json.dumps({
                    "id": rec["id"], "headline_en": hl_en, "body_en": body_en,
                    "quality_flags": validate_translation(rec.get("body_mr") or "", body_en),
                }, ensure_ascii=False) + "\n")

        finished += len(block)
        rate = finished / ((time.time() - t0) / 60)
        left = (len(records) - finished) / rate if rate else 0
        print(f"[JOB] {finished:,}/{len(records):,}  {rate:.0f} articles/min  ~{left:.0f} min left", flush=True)

    print("[JOB] done", flush=True)


if __name__ == "__main__":
    main()
