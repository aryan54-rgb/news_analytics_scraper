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


def baseline():
    # Old runs have runner logs, or on Windows a completed scraper log with
    # creation and modification times. Ignore aborted and copied logs.
    samples = {key: [] for key in SOURCES}
    fallback = {key: [] for key in SOURCES}
    for folder in LOGS.glob('*refresh_*'):
        if not folder.is_dir() or re.search(r'_\d{8}-\d{6}-\d{6}$', folder.name):
            continue
        recorded = events(tail(folder / 'runner.log'))
        for key in SOURCES:
            row = recorded.get(key, {})
            p = folder / (key + '.log')
            if row.get('code') == 0:
                end, duration = row['end'], row['end'] - row['start']
            elif not row and p.exists() and hasattr(p.stat(), 'st_birthtime'):
                if not re.search(r'>> Wrote |new this run:|sweep finished!', tail(p, 500)):
                    continue
                end = p.stat().st_mtime
                duration = end - p.stat().st_birthtime
            else:
                continue
            if 1 < duration < 86400:
                bucket = samples if folder.name.startswith('forward_refresh_') else fallback
                bucket[key].append((end, duration))
    return {k: samples[k] or fallback[k] for k in SOURCES}


def estimates(past):
    samples = {k: list(v) for k, v in BASE.items()}
    for run in past:
        for key, row in run['jobs'].items():
            if row.get('code') == 0:
                samples[key].append((row['end'], row['end'] - row['start']))
    return {k: dict(seconds=round(statistics.median(x[1] for x in sorted(v)[-3:])),
                    last=max(v)[0]) if v else {} for k, v in samples.items()}


def snapshot():
    past = history()
    run = current.copy() if current else (past[0] if past else None)
    if run and run['state'] == 'Running':
        if run.get('log'):
            run['jobs'] = events(tail(LOGS / run['log']))
        if run.get('folder'):
            for key, row in run['jobs'].items():
                if 'end' not in row:
                    matches = PROGRESS.findall(tail(LOGS / run['folder'] / (key + '.log')))
                    if matches:
                        n, total, unit = matches[-1]
                        row.update(done=int(n), total=int(total), unit=unit)
    return dict(run=run, history=past, sources=estimates(past), today=date.today().isoformat(),
                since=FORWARD_FROM, now=time.time())


def worker(run):
    args = [str(Path(sys.executable).with_name('python.exe') if os.name == 'nt' else sys.executable),
            '-u', 'run_pipeline.py']
    if run['selected']:
        args += ['--refresh', '--only', *run['selected']]
    code = 1
    try:
        with subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding='utf8', errors='replace',
                              env=dict(os.environ, PYTHONIOENCODING='utf-8'),
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
            for line in proc.stdout:
                line = line.strip()
                with LOCK:
                    run['messages'].append(line)
                    if line.startswith('Progress log:'):
                        path = Path(line.split(': ', 1)[1])
                        run['log'] = path.name
                        run['stamp'] = path.stem.removeprefix('pipeline_')
                    elif line.startswith('Collecting news'):
                        run['stage'] = 'Collecting news'
                        run['folder'] = f"forward_refresh_{date.today().isoformat()}_{run['stamp']}"
                    elif re.match(r'\d/5 ', line):
                        run['stage'] = line
            code = proc.wait()
    except Exception as exc:
        run['messages'].append(str(exc))
    with LOCK:
        if run.get('log'):
            run['jobs'] = events(tail(LOGS / run['log']))
        run.update(end=time.time(), state='Complete' if code == 0 else
                   'Stopped' if run.get('stopping') else 'Failed')
        tmp = HISTORY / (str(time.time_ns()) + '.tmp')
        tmp.write_text(json.dumps(run), encoding='utf8')
        tmp.replace(tmp.with_suffix('.json'))


def action(body):
    global current
    cmd = body.get('action')
    busy = current and current['state'] == 'Running'
    if cmd == 'stop' and busy and current['stage'] == 'Collecting news':
        folder = LOGS / current['folder']
        folder.mkdir(exist_ok=True, parents=True)
        (folder / 'stop.request').touch()
        current['stopping'] = True
    elif cmd == 'open':
        run = next((r for r in history() if r.get('stamp') == body.get('stamp') and r['state'] == 'Complete'), None)
        if not run or not re.fullmatch(r'\d{8}-\d{6}-\d{6}', run['stamp']):
            raise ValueError('Unknown export')
        os.startfile(ROOT / 'outputs/runs' / run['stamp'])
    elif cmd in ('refresh', 'offline'):
        if busy:
            raise ValueError('A run is already in progress.')
        keys = body.get('selected') if cmd == 'refresh' else []
        if not isinstance(keys, list) or (cmd == 'refresh' and not keys) or any(k not in SOURCES for k in keys):
            raise ValueError('Select at least one valid scraper.')
        current = dict(start=time.time(), state='Running', stage='Starting', selected=keys, jobs={}, messages=[])
        threading.Thread(target=worker, args=(current,)).start()
    else:
        raise ValueError('Action unavailable')
