"""Retry Google headline translations independently of SageMaker body work."""
import concurrent.futures
import hashlib
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'data/sagemaker/job2_preflight'
DEV = re.compile('[\u0900-\u097f]')
LOCAL = threading.local()


def translate(item):
    aid, text = item
    if not getattr(LOCAL, 'session', None):
        LOCAL.session = requests.Session()
    for attempt in range(2):
        try:
            response = LOCAL.session.get('https://translate.googleapis.com/translate_a/single', params={'client':'gtx','sl':'mr','tl':'en','dt':'t','q':text}, timeout=12)
            if response.status_code == 429:
                return aid, text, None, 'rate_limited'
            response.raise_for_status()
            data = response.json()
            english = ''.join(p[0] for p in data[0] if p and p[0]).strip()
            if english and not DEV.search(english):
                return aid, text, english, 'OK'
        except (requests.RequestException, ValueError, TypeError, IndexError):
            pass
        time.sleep(1 + attempt)
    return aid, text, None, 'retry_needed'


def main():
    manifest = [json.loads(line) for line in (WORK / 'headline_manifest.jsonl').read_text(encoding='utf-8').splitlines() if line]
    con = sqlite3.connect(ROOT / 'data/state/translation_corpus.sqlite', timeout=60)
    cache = sqlite3.connect(ROOT / 'data/state/translation.sqlite', timeout=60)
    tasks = []
    for row in manifest:
        current = con.execute('SELECT headline_en FROM translations WHERE article_id=?',(row['id'],)).fetchone()
        if current and current[0] and not DEV.search(current[0]):
            continue
        tasks.append((row['id'], row['headline']))
    print(f'Google headline retries started: {len(tasks)}', flush=True)
    fixed = failed = limited = 0
    with (WORK / 'headline_retries.jsonl').open('a', encoding='utf-8') as out:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            # Limit in-flight work so rate limiting stops new requests promptly.
            for start in range(0, len(tasks), 40):
                for aid, text, en, status in pool.map(translate, tasks[start:start+40]):
                    if en:
                        with con:
                            con.execute('UPDATE translations SET headline_en=? WHERE article_id=?',(en,aid))
                        with cache:
                            cache.execute('INSERT OR REPLACE INTO translations (sha,src,en,model) VALUES (?,?,?,?)',(hashlib.sha256(text.encode()).hexdigest(),text,en,'google_gtx'))
                        fixed += 1
                    else:
                        failed += 1
                        limited += status == 'rate_limited'
                    out.write(json.dumps({'id':aid,'headline_en':en,'status':status},ensure_ascii=False)+'\n')
                    out.flush()
                print(f'Headlines: {fixed} repaired, {failed} unresolved, {min(start+40,len(tasks))}/{len(tasks)} attempted', flush=True)
                if limited >= 5:
                    print('Google rate limit detected: stopping retries, preserving all results.', flush=True)
                    break
    report = {'requested':len(tasks),'fixed':fixed,'unresolved_attempts':failed,'rate_limited':limited,'attempted':fixed+failed}
    (WORK / 'headline_retry_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
