"""Loopback-only dashboard for the existing news pipeline."""
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import re
import statistics
import subprocess
import sys
import threading
import time
import webbrowser

from pipeline.run_forward_refresh import PARALLEL, WORDPRESS_SHARED, FORWARD_FROM

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / 'logs'
HISTORY = LOGS / 'dashboard'
HOST = '127.0.0.1:8765'
URL = 'http://' + HOST
SOURCES = [*PARALLEL, *WORDPRESS_SHARED]
LOCK = threading.Lock()
current = None
EVENT = re.compile(r'(START|END) (\w+) (?:exit=(-?\d+) )?([0-9T:.\-]+)')
PROGRESS = re.compile(r'PROGRESS (\d+)/(\d+) (\w+)')


def tail(path, size=32768):
    try:
        with path.open('rb') as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - size))
            return f.read().decode('utf-8', 'replace')
    except FileNotFoundError:
        return ''


def events(text):
    rows = {}
    for kind, key, code, stamp in EVENT.findall(text):
        if key not in SOURCES:
            continue
        try:
            ts = datetime.fromisoformat(stamp).timestamp()
        except ValueError:
            continue
        if kind == 'START':
            rows[key] = dict(start=ts)
        elif key in rows:
            rows[key].update(end=ts, code=int(code))
    return rows


def history():
    return [json.loads(p.read_text(encoding='utf8'))
            for p in sorted(HISTORY.glob('*.json'), reverse=True)[:50]]
