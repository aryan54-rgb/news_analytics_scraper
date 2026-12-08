#!/usr/bin/env python3
"""Large-Scale Marathi -> English News Translation Pipeline using IndicTrans2.

Features:
- Whole article translation (no summarization, full paragraph preservation)
- Local GPU acceleration on NVIDIA GTX 1650 (with automatic CPU fallback)
- Resumable SQLite checkpointing (safe against crashes, Ctrl-C, power outage)
- Wire copy body deduplication via SHA-256
- Automated quality validation (empty check, length ratio, residual script, digits)
- Concurrency-safe: writes exclusively to data/state/translation_corpus.sqlite
- Live terminal progress dashboard and periodic CSV export
"""

import argparse
import csv
import datetime
import gc
import hashlib
import json
import os
import re
import signal
import sqlite3
import sys
import time
from pathlib import Path

# Fix stdout encoding for Windows console
try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

# Ensure project root is in sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

try:
    from paths import CORPUS, DATA, LOGS, STATE
except ImportError:
    CORPUS = ROOT_DIR / "data" / "corpus"
    STATE = ROOT_DIR / "data" / "state"
    LOGS = ROOT_DIR / "logs"

import torch
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
from IndicTransToolkit.processor import IndicProcessor

# Constants
DEFAULT_MODEL = "prajdabre/rotary-indictrans2-indic-en-dist-200M"
SRC_LANG = "mar_Deva"
TGT_LANG = "eng_Latn"
DB_PATH = STATE / "translation_corpus.sqlite"
EXPORT_CSV_PATH = CORPUS / "articles_translated.csv"
LOG_FILE_PATH = LOGS / "translation_pipeline.log"

csv.field_size_limit(10**9)

# Devanagari detection & sentence chunking regex
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
# Split on Devanagari danda, exclamation, question mark, period, or newline
SENTENCE_SPLIT = re.compile(r"(?<=[।.!?\n])\s+")
# Marathi / Devanagari digits to standard Arabic digits
DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def sha256_text(text):
    """Compute SHA-256 hash of normalized text."""
    norm = re.sub(r"\s+", " ", (text or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def clean_text(text):
    """Clean minor tokenization artifacts and normalize spacing."""
    if not text:
        return ""
    # Remove escaped unicode artifacts like \u093c
    text = re.sub(r"\\u[0-9a-fA-F]{4}", "", text)
    # Fix spacing before punctuation
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    # Collapse multiple consecutive spaces
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def validate_translation(body_mr, body_en):
    """Perform fast, inexpensive automated quality checks."""
    flags = []
    
    if not body_en or not body_en.strip():
        return "EMPTY_OUTPUT"
    
    # 1. Length ratio check
    len_mr = len(body_mr)
    len_en = len(body_en)
    if len_mr > 100 and len_en < 0.22 * len_mr:
        flags.append("FLAG_SHORT")
    elif len_mr > 50 and len_en > 3.0 * len_mr:
        flags.append("FLAG_LONG")
        
    # 2. Residual Devanagari check
    dev_chars = len(DEVANAGARI.findall(body_en))
    if dev_chars > 15:
        flags.append("FLAG_DEV_REMAINING")
        
    # 3. Digit preservation check
    mr_digits = set(re.findall(r"\d", body_mr.translate(DEV_DIGITS)))
    en_digits = set(re.findall(r"\d", body_en))
    missing_digits = mr_digits - en_digits
    if len(mr_digits) >= 3 and len(missing_digits) > len(mr_digits) * 0.5:
        flags.append("FLAG_NUM_MISMATCH")
        
    return ";".join(flags) if flags else "OK"


class DatabaseManager:
    def __init__(self, db_path=DB_PATH):
        self.db_path = db_path
        self.conn = sqlite3.connect(self.db_path, timeout=60)
        self.conn.execute("PRAGMA busy_timeout=60000")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.init_schema()
        self.recover_stale_records()

    def init_schema(self):
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS translations (
                    article_id TEXT PRIMARY KEY,
                    url TEXT UNIQUE,
                    publisher TEXT,
                    published_date TEXT,
                    headline_mr TEXT,
                    headline_en TEXT,
                    body_mr TEXT,
                    body_en TEXT,
                    body_sha TEXT,
                    translation_status TEXT, -- PENDING, PROCESSING, COMPLETED, FAILED
                    translation_model TEXT,
                    attempts INTEGER DEFAULT 0,
                    quality_flags TEXT,
                    translated_at TEXT,
                    error_message TEXT
                )
            """)
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON translations(translation_status)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_body_sha ON translations(body_sha)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_pub ON translations(publisher)")

    def recover_stale_records(self):
        """Reset any records left in PROCESSING status back to PENDING on startup."""
        with self.conn:
            cur = self.conn.execute("UPDATE translations SET translation_status = 'PENDING' WHERE translation_status = 'PROCESSING'")
            if cur.rowcount > 0:
                print(f"[DB] Recovered {cur.rowcount} interrupted article(s) from PROCESSING -> PENDING.")

    def populate_from_corpus(self, corpus_path):
        """Seed the translations table with all Marathi articles from the corpus CSV if not already present."""
        print(f"[DB] Inspecting corpus {corpus_path.name} to seed database...")
        seeded = 0
        existing_urls = set(row[0] for row in self.conn.execute("SELECT url FROM translations"))
        
        insert_buffer = []
        with open(corpus_path, "r", encoding="utf-8-sig", errors="ignore") as f:
            reader = csv.DictReader(f)
            for row in reader:
                url = (row.get("url") or "").strip()
                if not url or url in existing_urls:
                    continue
                
                body = (row.get("body") or "").strip()
                hl = (row.get("headline") or "").strip()
                
                # Check if row has Devanagari text needing translation
                if not (DEVANAGARI.search(body) or DEVANAGARI.search(hl)):
                    continue
                
                source = (row.get("source") or "unknown").strip()
                pub_date = (row.get("published_iso") or row.get("published") or "").strip()
                art_id = f"{source}_{hashlib.md5(url.encode('utf-8')).hexdigest()[:12]}"
                body_sha = sha256_text(body)
                
                # Check if existing translated headline is available
                hl_en_existing = (row.get("headline_en") or "").strip()
                
                insert_buffer.append((
                    art_id, url, source, pub_date,
                    hl, hl_en_existing if hl_en_existing and not DEVANAGARI.search(hl_en_existing) else None,
                    body, None, body_sha,
                    "PENDING", DEFAULT_MODEL, 0, None, None, None
                ))
                existing_urls.add(url)
                
                if len(insert_buffer) >= 2000:
                    with self.conn:
                        self.conn.executemany("""
                            INSERT OR IGNORE INTO translations (
                                article_id, url, publisher, published_date,
                                headline_mr, headline_en, body_mr, body_en, body_sha,
                                translation_status, translation_model, attempts, quality_flags, translated_at, error_message
                            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """, insert_buffer)
                    seeded += len(insert_buffer)
                    insert_buffer = []

        if insert_buffer:
            with self.conn:
                self.conn.executemany("""
                    INSERT OR IGNORE INTO translations (
                        article_id, url, publisher, published_date,
                        headline_mr, headline_en, body_mr, body_en, body_sha,
                        translation_status, translation_model, attempts, quality_flags, translated_at, error_message
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, insert_buffer)
            seeded += len(insert_buffer)

        print(f"[DB] Database seeded with {seeded:,} new Marathi article(s).")

    def get_stats(self):
        """Return counts by translation status."""
        cur = self.conn.cursor()
        counts = {}
        for status, count in cur.execute("SELECT translation_status, count(*) FROM translations GROUP BY translation_status"):
            counts[status] = count
        total = cur.execute("SELECT count(*) FROM translations").fetchone()[0]
        counts["TOTAL"] = total
        return counts

    def fetch_pending_batch(self, batch_size=16):
        """Fetch next batch of articles requiring translation."""
        cur = self.conn.cursor()
        cur.execute("""
            SELECT article_id, url, publisher, published_date, headline_mr, headline_en, body_mr, body_sha, attempts
            FROM translations
            WHERE translation_status = 'PENDING'
            ORDER BY rowid ASC
            LIMIT ?
        """, (batch_size,))
        return cur.fetchall()

    def mark_processing(self, article_ids):
        with self.conn:
            self.conn.executemany(
                "UPDATE translations SET translation_status = 'PROCESSING' WHERE article_id = ?",
                [(aid,) for aid in article_ids]
            )

    def save_completed(self, updates):
        """Commit successfully translated articles."""
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self.conn:
            self.conn.executemany("""
                UPDATE translations SET
                    headline_en = ?,
                    body_en = ?,
                    translation_status = 'COMPLETED',
                    translation_model = ?,
                    quality_flags = ?,
                    translated_at = ?,
                    error_message = NULL
                WHERE article_id = ?
            """, [(hl_en, b_en, model, qf, now, aid) for aid, hl_en, b_en, model, qf in updates])

    def save_failed(self, article_id, error_msg):
        with self.conn:
            self.conn.execute("""
                UPDATE translations SET
                    translation_status = CASE WHEN attempts >= 2 THEN 'FAILED' ELSE 'PENDING' END,
                    attempts = attempts + 1,
                    error_message = ?
                WHERE article_id = ?
            """, (str(error_msg)[:500], article_id))

    def lookup_body_cache(self, body_sha):
        """Check if an identical Marathi body has already been translated."""
        cur = self.conn.cursor()
        res = cur.execute(
            "SELECT body_en FROM translations WHERE body_sha = ? AND translation_status = 'COMPLETED' AND body_en IS NOT NULL LIMIT 1",
            (body_sha,)
        ).fetchone()
        return res[0] if res else None

    def export_csv(self, output_path=EXPORT_CSV_PATH):
        """Export all translated articles to CSV."""
        cur = self.conn.cursor()
        rows = cur.execute("""
            SELECT article_id, publisher, url, published_date,
                   headline_mr, headline_en, body_mr, body_en,
                   translation_status, translation_model, translated_at, quality_flags
            FROM translations
            ORDER BY rowid ASC
        """)
        
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = output_path.with_suffix(".tmp")
        
        fieldnames = [
            "article_id", "publisher", "url", "published_date",
            "headline_mr", "headline_en", "body_mr", "body_en",
            "translation_status", "translation_model", "translated_at", "quality_flags"
        ]
        
        with open(temp_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(fieldnames)
            for row in rows:
                writer.writerow(row)
                
        temp_path.replace(output_path)


class IndicTransInferenceEngine:
    def __init__(self, model_name=DEFAULT_MODEL, device="cuda", batch_size=16):
        self.model_name = model_name
        self.device = device
        self.batch_size = batch_size
        self.dtype = torch.float16 if device == "cuda" else torch.float32

        print(f"[ENGINE] Initializing {model_name} on {self.device} ({self.dtype})...")
        t0 = time.time()
        self.tokenizer = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
        self.model = AutoModelForSeq2SeqLM.from_pretrained(
            model_name,
            trust_remote_code=True,
            torch_dtype=self.dtype,
            low_cpu_mem_usage=True
        ).to(self.device)
        self.model.eval()
        self.ip = IndicProcessor(inference=True)
        print(f"[ENGINE] Model ready in {time.time() - t0:.2f}s.")

    def translate_batch_chunks(self, text_list):
        """Batch-translate list of strings."""
        if not text_list:
            return []
            
        results = []
        for i in range(0, len(text_list), self.batch_size):
            batch = text_list[i:i + self.batch_size]
            pre = self.ip.preprocess_batch(batch, src_lang=SRC_LANG, tgt_lang=TGT_LANG)
            
            inputs = self.tokenizer(
                pre,
                truncation=True,
                padding="longest",
                max_length=512,
                return_tensors="pt",
                return_attention_mask=True
            ).to(self.device)
            
            with torch.inference_mode():
                outputs = self.model.generate(
                    **inputs,
                    max_length=512,
                    num_beams=1,
                    use_cache=True
                )
                
            decoded = self.tokenizer.batch_decode(outputs, skip_special_tokens=True, clean_up_tokenization_spaces=True)
            post = self.ip.postprocess_batch(decoded, lang=TGT_LANG)
            for text in post:
                results.append(clean_text(text))
                
        return results

    def translate_full_article(self, headline_mr, body_mr):
        """Translate complete headline and article body, strictly preserving all paragraphs."""
        # 1. Headline
        hl_en = ""
        if headline_mr and headline_mr.strip():
            if DEVANAGARI.search(headline_mr):
                hl_en = self.translate_batch_chunks([headline_mr.strip()])[0]
            else:
                hl_en = headline_mr.strip()

        # 2. Body - split by paragraph
        paragraphs = [p.strip() for p in body_mr.split("\n") if p.strip()]
        if not paragraphs:
            return hl_en, ""

        # Chunk paragraphs larger than 400 characters by sentence
        chunks_to_translate = []
        para_map = [] # list of (para_idx, chunk_count)
        
        for p_idx, para in enumerate(paragraphs):
            if len(para) <= 400:
                chunks_to_translate.append(para)
                para_map.append((p_idx, 1))
            else:
                sentences = [s.strip() for s in SENTENCE_SPLIT.split(para) if s.strip()]
                if not sentences:
                    sentences = [para]
                chunks_to_translate.extend(sentences)
                para_map.append((p_idx, len(sentences)))

        translated_chunks = self.translate_batch_chunks(chunks_to_translate)

        # Rebuild paragraphs
        reconstructed = []
        c_idx = 0
        for p_idx, count in para_map:
            p_parts = translated_chunks[c_idx:c_idx + count]
            c_idx += count
            reconstructed.append(" ".join(p_parts))

        body_en = "\n\n".join(reconstructed)
        return hl_en, body_en


class TranslationPipelineWorker:
    def __init__(self, db_mgr, engine, limit=None, export_interval=200):
        self.db = db_mgr
        self.engine = engine
        self.limit = limit
        self.export_interval = export_interval
        self.running = True
        
        # Register graceful exit handlers
        signal.signal(signal.SIGINT, self.handle_exit)
        signal.signal(signal.SIGTERM, self.handle_exit)

    def handle_exit(self, sig, frame):
        print("\n[WORKER] Interrupt received! Gracefully finishing current batch and checkpointing...")
        self.running = False

    def run(self):
        stats = self.db.get_stats()
        total_arts = stats.get("TOTAL", 0)
        completed_arts = stats.get("COMPLETED", 0)
        pending_arts = stats.get("PENDING", 0)
        
        print("\n" + "="*70)
        print("TRANSLATION PIPELINE WORKER STARTED")
        print("="*70)
        print(f"Device        : {self.engine.device.upper()}")
        print(f"Model         : {self.engine.model_name}")
        print(f"Batch Size    : {self.engine.batch_size}")
        print(f"Total Articles: {total_arts:,}")
        print(f"Completed     : {completed_arts:,}")
        print(f"Pending       : {pending_arts:,}")
        if self.limit:
            print(f"Limit for Run : {self.limit:,} articles")
        print("="*70 + "\n")

        session_processed = 0
        session_dedup_hits = 0
        t_start = time.time()
        last_export_time = time.time()
        last_export_count = completed_arts

        while self.running:
            if self.limit and session_processed >= self.limit:
                print(f"[WORKER] Reached limit of {self.limit} articles. Stopping.")
                break

            batch = self.db.fetch_pending_batch(batch_size=self.engine.batch_size)
            if not batch:
                print("[WORKER] No more pending articles found. Translation job completed!")
                break

            art_ids = [r[0] for r in batch]
            self.db.mark_processing(art_ids)

            completed_updates = []
            
            for art in batch:
                if not self.running:
                    break
                    
                aid, url, publisher, pub_date, hl_mr, hl_en_exist, body_mr, body_sha, attempts = art
                
                try:
                    # 1. Check if body can be deduplicated from wire copy
                    cached_body_en = self.db.lookup_body_cache(body_sha)
                    if cached_body_en:
                        session_dedup_hits += 1
                        # Translate only the headline
                        if hl_en_exist:
                            hl_en = hl_en_exist
                        elif hl_mr:
                            hl_en = self.engine.translate_batch_chunks([hl_mr])[0]
                        else:
                            hl_en = ""
                        body_en = cached_body_en
                        q_flag = "DEDUP_REUSED"
                    else:
                        # Full article translation
                        hl_en, body_en = self.engine.translate_full_article(hl_mr, body_mr)
                        if hl_en_exist and not hl_en:
                            hl_en = hl_en_exist
                        q_flag = validate_translation(body_mr, body_en)

                    completed_updates.append((aid, hl_en, body_en, self.engine.model_name, q_flag))
                    session_processed += 1
                    
                except Exception as e:
                    print(f"[ERROR] Failed article {aid} ({url}): {e}")
                    self.db.save_failed(aid, e)

            if completed_updates:
                self.db.save_completed(completed_updates)

            # Compute and display real-time terminal stats
            elapsed = time.time() - t_start
            speed = session_processed / elapsed if elapsed > 0 else 0
            current_total_done = completed_arts + session_processed
            pct = (current_total_done / total_arts * 100) if total_arts > 0 else 0
            remaining_arts = total_arts - current_total_done
            eta_mins = (remaining_arts / (speed * 60)) if speed > 0 else 0

            vram_info = ""
            if self.engine.device == "cuda":
                vram_mb = torch.cuda.max_memory_reserved() / (1024**2)
                vram_info = f" | VRAM: {vram_mb:.0f}MB"

            sys.stdout.write(
                f"\rTranslated: {current_total_done:,} / {total_arts:,} | {pct:.1f}% | "
                f"Speed: {speed * 60:.1f} arts/min ({speed:.2f} arts/sec) | "
                f"ETA: {eta_mins:.1f} min | Dedup: {session_dedup_hits}{vram_info}   "
            )
            sys.stdout.flush()

            # Incremental CSV export
            if session_processed % self.export_interval == 0 or (time.time() - last_export_time > 300):
                self.db.export_csv()
                last_export_time = time.time()

        # Final export and wrap-up
        print("\n\n[WORKER] Exporting final CSV dataset...")
        self.db.export_csv()
        
        total_time = time.time() - t_start
        final_stats = self.db.get_stats()
        print("\n" + "="*70)
        print("TRANSLATION RUN COMPLETE SUMMARY")
        print("="*70)
        print(f"Total Session Processed: {session_processed:,} articles")
        print(f"Wire Dedup Hits Reused : {session_dedup_hits:,} articles")
        print(f"Total Completed in DB  : {final_stats.get('COMPLETED', 0):,}")
        print(f"Remaining Pending in DB: {final_stats.get('PENDING', 0):,}")
        print(f"Failed in DB           : {final_stats.get('FAILED', 0):,}")
        print(f"Total Run Time         : {total_time/60:.2f} minutes ({total_time/3600:.2f} hours)")
        if session_processed > 0:
            print(f"Average Speed          : {session_processed / (total_time/60):.2f} articles/minute")
        print(f"Output SQLite Database : {self.db.db_path}")
        print(f"Output Published CSV   : {EXPORT_CSV_PATH}")
        print("="*70)


def main():
    parser = argparse.ArgumentParser(description="Large-Scale Marathi -> English IndicTrans2 Pipeline")
    parser.add_argument("--device", choices=["cuda", "cpu", "auto"], default="auto", help="Compute device")
    parser.add_argument("--batch-size", type=int, default=16, help="Batch size for chunk translation")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of articles to process in this run")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face model checkpoint")
    parser.add_argument("--status", action="store_true", help="Display translation database status and exit")
    parser.add_argument("--export-csv", action="store_true", help="Export translations to CSV and exit")
    parser.add_argument("--corpus", default="data/corpus/kumbh_corpus_relabeled.csv", help="Corpus CSV path to seed from")
    args = parser.parse_args()

    # Determine device
    if args.device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    else:
        device = args.device

    db_mgr = DatabaseManager()

    if args.status:
        stats = db_mgr.get_stats()
        print("\n=== Translation Database Status ===")
        for k, v in stats.items():
            print(f"  {k:<15}: {v:,}")
        return

    if args.export_csv:
        print(f"Exporting translations to {EXPORT_CSV_PATH}...")
        db_mgr.export_csv()
        print("Export completed successfully.")
        return

    # Seed DB from corpus if needed
    corpus_file = Path(args.corpus)
    if not corpus_file.exists():
        corpus_file = ROOT_DIR / args.corpus
    if not corpus_file.exists():
        corpus_file = CORPUS / "kumbh_corpus.csv"
        
    db_mgr.populate_from_corpus(corpus_file)

    engine = IndicTransInferenceEngine(
        model_name=args.model,
        device=device,
        batch_size=args.batch_size
    )

    worker = TranslationPipelineWorker(
        db_mgr=db_mgr,
        engine=engine,
        limit=args.limit
    )
    worker.run()


if __name__ == "__main__":
    main()
