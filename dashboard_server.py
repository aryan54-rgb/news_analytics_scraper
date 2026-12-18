"""Loopback-only dashboard for the existing news pipeline."""
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import re
import sqlite3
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
ADDED_PATTERNS = (
    re.compile(r'(?:Sweep complete!|Google News sweep finished!) Collected (\d+) new articles\.'),
    re.compile(r'new this run:\s*(\d+)'),
    re.compile(r"'kept':\s*(\d+)"),
)
COUNTS_LOCK = threading.Lock()
COUNTS_CACHE = {}

# Known single-publisher SQLite databases so we can count with SELECT count(*)
# in milliseconds rather than scanning hundreds of MB of JSON payloads.
SINGLE_SOURCE_DBS = {
    'abpmajha_state': 'abpmajha',
    'esakal_state': 'esakal',
    'hindustantimes_state': 'hindustantimes',
    'indianexpress_state': 'indianexpress',
    'lokmat_state': 'lokmat',
    'lokmattimes_state': 'lokmattimes',
    'mt_archive_state': 'mt',
    'mt_state': 'mt',
    'news18_state': 'news18',
    'news18marathi_state': 'news18marathi',
    'pudhari_state': 'pudhari',
    'punekarnews_state': 'punekarnews',
    'punemirror_state': 'punemirror',
    'urbanacres_state': 'urbanacres',
    'epunyanagari_state': 'epunyanagari',
    'saamtv_state': 'saamtv',
    'sarkarnama_state': 'sarkarnama',
    'timesofindia_state': 'timesofindia',
    'toi_state': 'timesofindia',
    'tv9marathi_state': 'tv9marathi',
}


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


def _read_db_counts(path, stat):
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    with COUNTS_LOCK:
        cached = COUNTS_CACHE.get(key)
    if cached is not None:
        return cached

    stem = path.stem
    single_source = SINGLE_SOURCE_DBS.get(stem)
    counts = {}
    urls = None
    try:
        con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1.0)
    except sqlite3.Error:
        return {'counts': {}, 'urls': None, 'single_source': single_source}

    try:
        cols = {row[1] for row in con.execute('PRAGMA table_info(articles)')}
        if not cols:
            result = {'counts': {}, 'urls': None, 'single_source': single_source}
        elif single_source:
            if 'url' in cols and stem in ('timesofindia_state', 'toi_state', 'mt_state', 'mt_archive_state'):
                urls = frozenset(row[0] for row in con.execute('SELECT url FROM articles') if row[0])
                counts = {single_source: len(urls)}
            else:
                cnt = con.execute('SELECT count(*) FROM articles').fetchone()[0]
                counts = {single_source: cnt} if cnt else {}
            result = {'counts': counts, 'urls': urls, 'single_source': single_source}
        else:
            for src, cnt in con.execute("SELECT json_extract(payload, '$.source'), count(*) FROM articles GROUP BY 1"):
                name = src or stem
                counts[name] = counts.get(name, 0) + cnt
            result = {'counts': counts, 'urls': None, 'single_source': None}
    except sqlite3.Error:
        return {'counts': {}, 'urls': None, 'single_source': single_source}
    finally:
        con.close()

    with COUNTS_LOCK:
        # Drop older snapshots for this same file path to keep memory bounded.
        stale = [k for k in COUNTS_CACHE if k[0] == str(path) and k != key]
        for k in stale:
            COUNTS_CACHE.pop(k, None)
        COUNTS_CACHE[key] = result
    return result


def _parse_added_from_log(path):
    text = tail(path, 8192)
    if not text:
        return None
    for pattern in ADDED_PATTERNS:
        matches = pattern.findall(text)
        if matches:
            return int(matches[-1])
    return None


def _latest_sweep_added(run):
    if not run or not run.get('folder'):
        return None, {}
    folder = LOGS / run['folder']
    if not folder.is_dir():
        return None, {}
    by_job = {}
    for job_key in run.get('selected') or SOURCES:
        added = _parse_added_from_log(folder / f'{job_key}.log')
        if added is not None:
            by_job[job_key] = added
    return {
        'state': run.get('state'),
        'start': run.get('start'),
        'end': run.get('end'),
        'stamp': run.get('stamp'),
        'added_total': sum(by_job.values()),
        'jobs_reported': len(by_job),
    }, by_job


def article_counts():
    state_dir = ROOT / 'data' / 'state'
    totals = {}
    url_sets = {}
    if state_dir.is_dir():
        for path in sorted(state_dir.glob('*.sqlite')):
            if path.name.startswith('translation') or '.before_' in path.name:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            entry = _read_db_counts(path, stat)
            if entry['urls'] is not None and entry['single_source']:
                src = entry['single_source']
                url_sets.setdefault(src, set()).update(entry['urls'])
            else:
                for src, cnt in entry['counts'].items():
                    if cnt > 0:
                        totals[src] = totals.get(src, 0) + cnt
    for src, urls in url_sets.items():
        if urls:
            totals[src] = totals.get(src, 0) + len(urls)

    with LOCK:
        past = history()
        sweep = current.copy() if (current and current.get('folder')) else next(
            (r for r in past if r.get('folder')), None
        )
    latest_sweep, added_by_job = _latest_sweep_added(sweep)

    def job_added(source):
        if source == 'mt':
            parts = [added_by_job[k] for k in ('mt', 'mt_archive') if k in added_by_job]
            return sum(parts) if parts else None
        return added_by_job.get(source)

    publishers = []
    gnews_total = 0
    gnews_pubs = 0
    web_total = 0
    web_pubs = 0
    primary_count = 0

    for source, count in sorted(totals.items(), key=lambda item: (-item[1], item[0])):
        if source.startswith('gnews_'):
            channel = 'gnews'
            gnews_total += count
            gnews_pubs += 1
            added = None
        elif source.startswith('web_'):
            channel = 'web'
            web_total += count
            web_pubs += 1
            added = None
        else:
            channel = 'primary'
            primary_count += 1
            added = job_added(source)
        publishers.append({
            'source': source,
            'channel': channel,
            'total': count,
            'added': added,
        })

    return {
        'total': sum(totals.values()),
        'publisher_count': len(publishers),
        'primary_count': primary_count,
        'latest_sweep': latest_sweep,
        'groups': {
            'gnews': {'total': gnews_total, 'added': added_by_job.get('gnews'), 'publishers': gnews_pubs},
            'web': {'total': web_total, 'added': added_by_job.get('web'), 'publishers': web_pubs},
        },
        'publishers': publishers,
        'now': time.time(),
    }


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


STATIC_MIMES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.woff2': 'font/woff2',
    '.woff': 'font/woff',
    '.json': 'application/json; charset=utf-8',
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, mime='application/json; charset=utf-8', code=200):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type', mime if ';' in mime or not mime.startswith(('text/', 'application/')) else mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get('Host') != HOST:
            return self.send_error(403)
        path = self.path.split('?', 1)[0]
        dist_dir = (ROOT / 'dashboard').resolve()
        if path in ('/', '/articles'):
            return self.reply((dist_dir / 'index.html').read_bytes(), STATIC_MIMES['.html'])
        if path == '/article-counts':
            return self.reply(article_counts())
        if path.startswith('/assets/'):
            target = (dist_dir / path.lstrip('/')).resolve()
            if target.is_relative_to(dist_dir) and target.is_file():
                mime = STATIC_MIMES.get(target.suffix.lower(), 'application/octet-stream')
                return self.reply(target.read_bytes(), mime)
            return self.send_error(404)
        with LOCK:
            if path == '/state':
                return self.reply(snapshot())
            if path.startswith('/log/'):
                key = path[5:]
                runs = history()
                run = current or (runs[0] if runs else {})
                if key == 'pipeline':
                    return self.reply(tail(LOGS / run.get('log', 'none'), 4000) + '\n' + '\n'.join(run.get('messages', [])))
                if key in SOURCES and run.get('folder'):
                    return self.reply(tail(LOGS / run['folder'] / (key + '.log'), 5000))
                return self.reply('')
        self.send_error(404)

    def do_POST(self):
        if self.path != '/action' or self.headers.get('Host') != HOST or self.headers.get('Origin') != URL:
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size < 4096:
                raise ValueError('Invalid request size')
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError('Invalid request')
            with LOCK:
                action(body)
            self.reply(True)
        except (ValueError, OSError) as exc:
            self.reply(str(exc), code=400)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False


if __name__ == '__main__':
    HISTORY.mkdir(exist_ok=True, parents=True)
    BASE = baseline()
    try:
        server = Server(('127.0.0.1', 8765), Handler)
    except OSError:
        webbrowser.open(URL)
    else:
        if '--no-browser' not in sys.argv:
            webbrowser.open(URL)
        server.serve_forever()
