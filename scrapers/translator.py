#!/usr/bin/env python3
"""
translator.py
-------------
Zero-dependency, high-throughput live translation hook for regional news scrapers.
Translates Marathi/Hindi text to English on-the-fly using Google Translate engine
with automatic SQLite caching to prevent redundant requests.
"""

import hashlib
import json
import re
import sqlite3
import sys
import urllib.parse
import urllib.request
from pathlib import Path

# Paths
ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "state" / "translation.sqlite"

# Devanagari detection regex
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

_CACHE_CONN = None


def _get_cache_conn():
    global _CACHE_CONN
    if _CACHE_CONN is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_CONN = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
        with _CACHE_CONN:
            _CACHE_CONN.execute("""
                CREATE TABLE IF NOT EXISTS translations (
                    sha TEXT PRIMARY KEY,
                    src TEXT,
                    en TEXT,
                    model TEXT
                )
            """)
    return _CACHE_CONN


def translate_text(text, src_lang="mr", tgt_lang="en", timeout=8):
    """
    Translate text from src_lang to tgt_lang.
    Returns original text immediately if no Devanagari characters are present.
    Caches translations to SQLite.
    """
    if not text or not isinstance(text, str):
        return ""

    text = text.strip()
    if not text:
        return ""

    # If text is already in Latin/English script, return as-is
    if not DEVANAGARI_RE.search(text):
        return text

    # Check cache (compatible with translation.sqlite schema)
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    conn = _get_cache_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT en FROM translations WHERE sha = ?", (text_hash,))
        row = cur.fetchone()
        if row and row[0]:
            return row[0]
    except Exception:
        pass

    # Live Google Translate API request
    try:
        url = (
            "https://translate.googleapis.com/translate_a/single?client=gtx"
            f"&sl={src_lang}&tl={tgt_lang}&dt=t&q=" + urllib.parse.quote(text)
        )
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                )
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data and isinstance(data, list) and isinstance(data[0], list):
                translated_parts = [part[0] for part in data[0] if part and part[0]]
                translated = "".join(translated_parts).strip()
                if translated:
                    # Save to cache
                    with conn:
                        conn.execute(
                            "INSERT OR REPLACE INTO translations (sha, src, en, model) VALUES (?, ?, ?, ?)",
                            (text_hash, text, translated, "google_gtx"),
                        )
                    return translated
    except Exception:
        # Fallback to original text on any network blip
        pass

    return text
