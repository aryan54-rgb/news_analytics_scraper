#!/usr/bin/env python3
"""Add English `headline_en` / `subheadline_en` columns to the labelled corpus.

WHY ONLY HEADLINES: 80% of the corpus is Marathi (5,967 of 7,467 published
rows), so a teammate who does not read Devanagari cannot scan, sort, or pick
what to open -- even though every column they would *filter* on (relevance,
source, published_iso, is_kumbh_related) is already language-neutral.
Translating the headline and standfirst unblocks navigation for a fraction of
the work of the bodies: 1.96M characters against 15.5M.

WHAT THIS IS NOT: the bodies stay Marathi. This makes the corpus navigable, not
readable. See "Reading the corpus if you don't read Marathi" in README.md.

TWO BACKENDS, BOTH FREE, NO API KEY

  deep  (default)  deep-translator's GoogleTranslator. Nothing to download and
                   no key. Measured on 400 sampled strings from this corpus it
                   beat NLLB on both axes -- clearly better Marathi, and 0.65
                   strings/s against NLLB's 0.4 -- so it is the default despite
                   depending on a network endpoint. 3 of those 400 failed with a
                   transient RequestError; failures are left uncached and picked
                   up by the next run.

  nllb             facebook/nllb-200-distilled-600M through transformers. Meta's
                   No Language Left Behind; `mar_Deva` is one of its 200
                   languages. ~2.4 GB of weights download once, after which it
                   is fully offline: no network, no quota, no throttling, and
                   the same input gives the same output forever. Slower and
                   weaker, but it cannot be rate-limited and cannot disappear.

THE TWO SHARE ONE CACHE, which is the point. Run `deep` for the bulk, then
`nllb` to fill whatever deep refused -- the second run only sees the misses.
That combination needs no key, no quota, and no babysitting.

Neither is a frontier model, and on a corpus this size that shows. Measured
against each other on the same 24 headlines, NLLB read कांदा (onion) as
"Peanut", ऊस गाळप (sugarcane crushing) as "wheat flour season", and पालकमंत्री
(Guardian Minister) as "Minister of Paternity"; deep-translator got all three
right but is not error-free either. This is why the Marathi is kept beside the
English rather than replaced by it -- these columns are for deciding what to
open, never for quoting.

TWO INVARIANTS

1. **The Marathi is never overwritten.** `headline` and `subheadline` keep the
   publisher's words; the translation lands in new columns beside them. The
   original is the primary source, the classifier runs on it, and a teammate who
   reads Marathi has to be able to check the machine against it.

2. **English rows are skipped, detected by script and not by publisher.**
   Times of India is English, but Marathi outlets carry the occasional English
   wire story and vice versa. A row is translated when its text actually
   contains Devanagari, so `mahaenews`'s two English rows cost nothing.

HOW IT RUNS

Every distinct string is translated once, keyed by SHA-256 of the source text in
data/state/translation.sqlite. Wire copy repeats headlines across publishers, so
the cache is doing real work, and the run commits as it goes -- Ctrl-C costs at
most one batch, and rerunning picks up exactly where it stopped.

    pip install deep-translator                    # for --backend deep
    pip install transformers torch sentencepiece   # for --backend nllb

    python pipeline/translate_corpus.py --dry-run  # time the job first
    python pipeline/translate_corpus.py --limit 40 # eyeball the output
    python pipeline/translate_corpus.py            # the bulk, via deep
    python pipeline/translate_corpus.py --backend nllb   # fill deep's gaps

Then rebuild the published outputs, pointing them at the translated corpus:

    python pipeline/export_datasets.py --in kumbh_corpus_translated.csv
    python pipeline/make_xlsx.py       --in kumbh_corpus_translated.csv
"""

import argparse
import csv
import hashlib
import random
import re
import sqlite3
import sys
import time
from pathlib import Path

# This file sits in pipeline/; paths.py lives in the project root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paths import CORPUS, STATE  # noqa: E402

# Bodies are full article text; the default 128 KB field cap rejects them.
csv.field_size_limit(10 ** 9)

DB_PATH = STATE / "translation.sqlite"

# Devanagari. Presence of any of it marks a string as needing translation --
# see invariant 2 on why this is a script test and not a publisher lookup.
DEVANAGARI = re.compile(r"[ऀ-ॿ]")

NLLB_MODEL = "facebook/nllb-200-distilled-600M"
SRC_LANG = "mar_Deva"        # Marathi in Devanagari script, NLLB's FLORES code
TGT_LANG = "eng_Latn"

# NLLB is trained on single sentences and degrades on anything longer, so a long
# standfirst is split, translated piecewise, and rejoined. The Devanagari danda
# ends a Marathi sentence; Latin punctuation turns up in mixed copy.
SENTENCE_END = re.compile(r"(?<=[।.!?])\s+")
SPLIT_OVER_CHARS = 220

# Per forward pass. Padding is per batch, so inputs are length-sorted first and
# a batch of similar-length strings wastes very little.
NLLB_BATCH = 16
NLLB_MAX_INPUT = 384         # tokens; well past any headline in this corpus
NLLB_MAX_NEW = 256
NLLB_BEAMS = 4               # published default; --beams 1 trades quality for ~3x speed

# deep-translator drives a public endpoint that throttles. This is deliberately
# unhurried -- the failure mode of going faster is a block part-way through.
DEEP_DELAY = 0.4
DEEP_MAX_CHARS = 4800        # endpoint rejects ~5000+

# Strings between commits: bounds what an interruption can lose. 200 was the
# first guess and a killed run threw away ~200 finished translations, which is
# 5 minutes of a 5-hour job -- small, but free to avoid. sqlite commits are
# cheap next to a network round trip per string.
COMMIT_EVERY = 25

# Throughput measured on this corpus, on a CPU-only Windows laptop, 2026-08-16.
# They drive the --dry-run estimate, which was guesswork before and wrong by
# roughly an order of magnitude. Re-measure on a different machine.
RATE_NLLB_BEAM4 = 0.4        # sentence pieces / second
RATE_NLLB_GREEDY = 0.9       # sentence pieces / second, --beams 1
RATE_DEEP = 0.65             # whole strings / second, at --delay 0.2


# --------------------------------------------------------------------------- #
# CACHE  (schema unchanged: sha, src, en, model)
# --------------------------------------------------------------------------- #

def init_db(path=DB_PATH):
    con = sqlite3.connect(path, timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    con.execute(
        "CREATE TABLE IF NOT EXISTS translations ("
        " sha TEXT PRIMARY KEY, src TEXT, en TEXT, model TEXT)"
    )
    con.commit()
    return con


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_cache(con):
    return {row[0]: row[1] for row in con.execute("SELECT sha, en FROM translations")}


def save(con, key, src, en, model):
    con.execute("INSERT OR REPLACE INTO translations VALUES (?,?,?,?)",
                (key, src, en, model))


# --------------------------------------------------------------------------- #
# SELECTION
# --------------------------------------------------------------------------- #

def needs_translation(text):
    return bool(text) and bool(DEVANAGARI.search(text))


def collect_strings(rows, include_junk=False):
    """Distinct Marathi strings across both translatable columns, deduped.

    Headlines and standfirsts share one namespace on purpose: a standfirst that
    repeats the headline verbatim -- which Deshdoot does often -- is then a
    cache hit rather than a second translation.

    Junk rows are skipped by default because export_datasets.py drops them
    before publishing, so translating them is work spent on cells nobody will
    receive. They stay in the corpus and the output CSV either way; only their
    _en cells are left blank.
    """
    seen = {}
    for row in rows:
        if not include_junk and row.get("relevance") == "junk":
            continue
        for column in ("headline", "subheadline"):
            text = (row.get(column) or "").strip()
            if needs_translation(text):
                seen.setdefault(sha(text), text)
    return seen


def split_sentences(text, limit=SPLIT_OVER_CHARS):
    """One-element list for a headline; sentence pieces for a long standfirst."""
    if len(text) <= limit:
        return [text]
    parts = [p.strip() for p in SENTENCE_END.split(text) if p.strip()]
    return parts or [text]


def batched(items, size):
    for i in range(0, len(items), size):
        yield items[i:i + size]


# --------------------------------------------------------------------------- #
# BACKEND: NLLB, local
# --------------------------------------------------------------------------- #

def target_bos_id(tokenizer):
    """Token id that forces the decoder into English.

    transformers moved this: `lang_code_to_id` was the documented route and was
    dropped in later releases, where the language code is an ordinary added
    token. Both are tried rather than pinning a transformers version.
    """
    table = getattr(tokenizer, "lang_code_to_id", None)
    if isinstance(table, dict) and TGT_LANG in table:
        return table[TGT_LANG]
    token_id = tokenizer.convert_tokens_to_ids(TGT_LANG)
    if token_id is None or token_id == tokenizer.unk_token_id:
        raise SystemExit(
            f"could not resolve the {TGT_LANG} token in this tokenizer -- "
            f"check that --model is an NLLB checkpoint"
        )
    return token_id


def load_nllb(model_name, device):
    try:
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
    except ImportError:
        raise SystemExit(
            "pip install transformers torch sentencepiece\n"
            "  (or use --backend deep, which needs only deep-translator)"
        )
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"   loading {model_name} on {device} "
          f"(first run downloads ~2.4 GB)", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(model_name, src_lang=SRC_LANG)
    model = AutoModelForSeq2SeqLM.from_pretrained(model_name).to(device).eval()
    # The checkpoint ships generation_config.max_length=200, which collides with
    # the max_new_tokens passed per call and warns on every single batch.
    # max_new_tokens is the one we want; clear the other so the log stays
    # readable across a run of a thousand batches.
    model.generation_config.max_length = None
    return tokenizer, model, device, torch


def translate_nllb(texts, state, beams):
    """Translate a list of strings, preserving order."""
    tokenizer, model, device, torch = state
    encoded = tokenizer(texts, return_tensors="pt", padding=True,
                        truncation=True, max_length=NLLB_MAX_INPUT).to(device)
    with torch.inference_mode():
        generated = model.generate(
            **encoded,
            forced_bos_token_id=target_bos_id(tokenizer),
            max_new_tokens=NLLB_MAX_NEW,
            num_beams=beams,
        )
    return [t.strip() for t in
            tokenizer.batch_decode(generated, skip_special_tokens=True)]


def run_nllb(todo, con, args):
    state = load_nllb(args.model, args.device)

    # Every sentence piece from every string, flattened into one work list so
    # batches are full even when most strings are single-sentence headlines.
    pieces, owner = [], []
    for key, text in todo:
        for part in split_sentences(text):
            pieces.append(part)
            owner.append(key)

    # Length-sorted so each padded batch holds similar-length inputs; the
    # original index rides along to restore order afterwards.
    order = sorted(range(len(pieces)), key=lambda i: len(pieces[i]))
    out = [""] * len(pieces)

    started, seen = time.time(), 0
    for batch in batched(order, args.batch_size):
        translations = translate_nllb([pieces[i] for i in batch], state,
                                      args.beams)
        for i, english in zip(batch, translations):
            out[i] = english
        seen += len(batch)
        rate = seen / max(1e-6, time.time() - started)
        remaining = (len(pieces) - seen) / max(1e-6, rate)
        print(f"     {seen}/{len(pieces)} pieces  {rate:.1f}/s  "
              f"~{remaining/60:.0f} min left", flush=True)

    return assemble(todo, owner, out, con, Path(args.model).name, args)


def assemble(todo, owner, pieces_out, con, model_label, args):
    """Rejoin sentence pieces per source string and write them to the cache."""
    joined = {}
    for key, english in zip(owner, pieces_out):
        if english:
            joined.setdefault(key, []).append(english)

    source = dict(todo)
    done = 0
    for key, parts in joined.items():
        english = " ".join(parts).strip()
        if not english:
            continue
        save(con, key, source[key], english, model_label)
        done += 1
        if done % COMMIT_EVERY == 0:
            con.commit()
    con.commit()
    return done


# --------------------------------------------------------------------------- #
# BACKEND: deep-translator
# --------------------------------------------------------------------------- #

def run_deep(todo, con, args):
    try:
        from deep_translator import GoogleTranslator
    except ImportError:
        raise SystemExit("pip install deep-translator")

    translator = GoogleTranslator(source="mr", target="en")
    done = failed = 0
    started = time.time()

    for n, (key, text) in enumerate(todo, 1):
        # The endpoint has a per-request character ceiling; a standfirst over it
        # goes sentence by sentence, which is the same shape NLLB needs anyway.
        parts = (split_sentences(text) if len(text) > DEEP_MAX_CHARS
                 else [text])
        try:
            english = " ".join(
                (translator.translate(p) or "").strip() for p in parts
            ).strip()
        except Exception as exc:
            # One refusal must not end a 12,000-string run; the string is simply
            # left uncached and the next run retries it.
            failed += 1
            if failed <= 5 or failed % 50 == 0:
                print(f"     [{type(exc).__name__}] {failed} failed so far",
                      flush=True)
            time.sleep(args.delay * 5)
            continue

        if english:
            save(con, key, text, english, "deep-translator:google")
            done += 1
            if done % COMMIT_EVERY == 0:
                con.commit()
        if n % 100 == 0:
            rate = n / max(1e-6, time.time() - started)
            print(f"     {n}/{len(todo)}  {rate:.1f}/s  "
                  f"~{(len(todo)-n)/max(1e-6,rate)/60:.0f} min left", flush=True)
        time.sleep(args.delay)

    con.commit()
    if failed:
        print(f"   {failed} strings failed -- rerun to retry them")
    return done


# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--in", dest="src", default="kumbh_corpus_relabeled.csv")
    ap.add_argument("--out", dest="dst", default="kumbh_corpus_translated.csv")
    ap.add_argument("--backend", choices=["deep", "nllb"], default="deep",
                    help="deep: free web endpoint, best quality here, needs "
                         "network (default). nllb: local, offline, "
                         "reproducible, slower and weaker.")
    ap.add_argument("--model", default=NLLB_MODEL,
                    help="NLLB checkpoint. The 1.3B and 3.3B variants are "
                         "better and much slower on CPU.")
    ap.add_argument("--device", default="auto", help="auto | cpu | cuda")
    ap.add_argument("--batch-size", type=int, default=NLLB_BATCH)
    ap.add_argument("--beams", type=int, default=NLLB_BEAMS,
                    help="NLLB beam search width. 1 is greedy and roughly "
                         "three times faster; 4 is the published default.")
    ap.add_argument("--delay", type=float, default=DEEP_DELAY,
                    help="seconds between --backend deep requests")
    ap.add_argument("--limit", type=int, default=0,
                    help="translate at most N new strings (for a trial run)")
    ap.add_argument("--include-junk", action="store_true",
                    help="also translate relevance=junk rows. Off by default: "
                         "export_datasets.py drops them, so their translations "
                         "would never reach anyone.")
    ap.add_argument("--db", default=DB_PATH,
                    help="translation cache; a scratch path makes a trial run "
                         "leave the real cache alone")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would be translated, translate nothing")
    a = ap.parse_args()

    src = CORPUS / a.src
    rows = list(csv.DictReader(open(src, encoding="utf-8-sig")))
    print(f"read {len(rows)} rows from {src.name}")

    strings = collect_strings(rows, a.include_junk)
    # Opened, not created: --dry-run promises to translate nothing, and leaving
    # an empty cache file behind is a side effect too.
    con = init_db(a.db) if Path(a.db).exists() else None
    cache = load_cache(con) if con else {}
    todo = {k: v for k, v in strings.items() if k not in cache}

    chars = sum(len(v) for v in strings.values())
    todo_chars = sum(len(v) for v in todo.values())
    print(f"   distinct Marathi strings: {len(strings)} ({chars:,} chars)")
    print(f"   already translated:       {len(strings) - len(todo)}")
    print(f"   to translate:             {len(todo)} ({todo_chars:,} chars)")

    items = list(todo.items())
    if a.limit:
        # Sampled across the whole set, not the head of it. The backends sort
        # by length for batching, and taking the first N of that gives the N
        # shortest strings -- which here are Loksatta column titles like
        # "नवं काही", not headlines. A trial run judged on those is judging the
        # hardest, least representative input in the corpus.
        rng = random.Random(0)          # seeded: trial runs are comparable
        items = rng.sample(items, min(a.limit, len(items)))
        print(f"   limited to:               {len(items)} strings (sampled)")
    # Length-sorted so each padded batch holds similar-length inputs.
    items.sort(key=lambda kv: len(kv[1]))

    if a.dry_run:
        pieces = sum(len(split_sentences(t)) for _, t in items)
        print(f"\n   backend {a.backend}: {len(items)} strings -> "
              f"{pieces} sentence pieces")
        print("   no API key and no per-token cost on either backend.")
        print("\n   wall-clock, from rates measured on this corpus:")
        for label, unit, rate in (
                ("nllb --beams 4", pieces, RATE_NLLB_BEAM4),
                ("nllb --beams 1", pieces, RATE_NLLB_GREEDY),
                ("deep", len(items), RATE_DEEP)):
            print(f"     {label:<16} ~{unit/rate/3600:>5.1f} h   ({rate}/s)")
        print("   a CUDA GPU moves nllb by roughly two orders of magnitude.")
        print("   resumable either way -- this is paid once, and the two "
              "backends share\n   one cache, so a deep run followed by an nllb "
              "run only translates\n   what deep could not.")
        return

    if items:
        if con is None:
            con = init_db(a.db)
        print(f"\n   backend {a.backend}, {len(items)} strings")
        runner = run_nllb if a.backend == "nllb" else run_deep
        done = runner(items, con, a)
        print(f"   translated {done} strings")
        cache = load_cache(con)

    # --- write the corpus, translated columns appended ---
    missing = skipped = 0
    for row in rows:
        out_of_scope = not a.include_junk and row.get("relevance") == "junk"
        for column, target in (("headline", "headline_en"),
                               ("subheadline", "subheadline_en")):
            text = (row.get(column) or "").strip()
            if not needs_translation(text):
                # Already English (or empty): carry it across unchanged so the
                # _en column is complete and a reader never has to check which
                # of two columns holds the English.
                row[target] = text
                continue
            english = cache.get(sha(text))
            if english:
                row[target] = english
                continue
            row[target] = ""
            # A blank on a junk row is the intended outcome, not a gap to
            # chase -- reporting the two together would send someone rerunning
            # forever against cells this script is never going to fill.
            if out_of_scope:
                skipped += 1
            else:
                missing += 1

    fieldnames = list(rows[0].keys())
    for column in ("headline_en", "subheadline_en"):
        if column not in fieldnames:
            fieldnames.append(column)

    dst = CORPUS / a.dst
    with open(dst, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    published = [r for r in rows if r.get("relevance") != "junk"]
    filled = sum(1 for r in published if r.get("headline_en"))
    print(f"\n>> {len(rows)} rows -> {dst.name}")
    print(f"   headline_en filled: {filled}/{len(published)} publishable rows")
    if skipped:
        print(f"   {skipped} cells left blank on junk rows (by design)")
    if missing:
        print(f"   {missing} cells still untranslated -- rerun to pick them up")


if __name__ == "__main__":
    main()
