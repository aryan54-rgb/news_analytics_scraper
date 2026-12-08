"""Prepare only new usable articles for the second, body-only cloud job."""
import csv
import datetime
import hashlib
import json
import re
import sqlite3
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'data/sagemaker/job2_preflight'


def main():
    csv.field_size_limit(10**9)
    con = sqlite3.connect(ROOT / 'data/state/translation_corpus.sqlite', timeout=60)
    backup = WORK / 'translation_corpus.before_job2.sqlite'
    if not backup.exists():
        with sqlite3.connect(backup) as dest:
            con.backup(dest)
    print('Translation DB backup saved', flush=True)
    known = {r[0] for r in con.execute('SELECT url FROM translations')}
    records, reused, manifest = [], 0, []
    with (ROOT / 'data/corpus/kumbh_corpus_relabeled.csv').open(encoding='utf-8-sig', newline='') as f, con:
        for row in csv.DictReader(f):
            url = (row.get('url') or '').strip()
            body = (row.get('body') or '').strip()
            headline = (row.get('headline') or '').strip()
            if not url or url in known or row.get('relevance') == 'junk':
                continue
            if not re.search('[\u0900-\u097f]', body + headline):
                continue
            aid = f"{row['source']}_{hashlib.md5(url.encode()).hexdigest()[:12]}"
            sha = hashlib.sha256(re.sub(r'\s+', ' ', body.lower()).encode()).hexdigest()
            hl_en = (row.get('headline_en') or '').strip()
            good_hl = hl_en if hl_en and not re.search('[\u0900-\u097f]', hl_en) else None
            cached = con.execute("SELECT body_mr,body_en,translation_model FROM translations WHERE body_sha=? AND translation_status='COMPLETED' AND quality_flags='OK' AND trim(body_en)!=''", (sha,)).fetchall()
            match = next((r for r in cached if (r[0] or '').strip() == body), None)
            con.execute('''INSERT INTO translations (article_id,url,publisher,published_date,headline_mr,headline_en,body_mr,body_en,body_sha,translation_status,translation_model,attempts,quality_flags,translated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (aid,url,row['source'],row.get('published_iso') or '',headline,good_hl,body,match[1] if match else None,sha,'COMPLETED' if match else 'PENDING',match[2] if match else None,0,'DEDUP_REUSED' if match else None,datetime.datetime.now(datetime.timezone.utc).isoformat() if match else None))
            known.add(url)
            manifest.append({'id':aid,'url':url,'source':row['source'],'headline':headline,'headline_en':good_hl,'subheadline':row.get('subheadline') or '', 'subheadline_en':row.get('subheadline_en') or ''})
            if match:
                reused += 1
                continue
            records.append({'id':aid,'headline_mr':headline,'headline_en':good_hl,'body_mr':body,'body_only':True})
    if not manifest:
        raise SystemExit('No new rows: refusing to overwrite an existing prepared run; inspect its manifest.')
    for name, rows in [('pending.jsonl', records), ('headline_manifest.jsonl', manifest)]:
        with (WORK / name).open('w', encoding='utf-8') as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
    with tarfile.open(WORK / 'sourcedir.tar.gz', 'w:gz') as tar:
        for name in ('translate_job.py', 'requirements.txt'):
            tar.add(ROOT / 'pipeline/sagemaker_translate' / name, arcname=name)
        tar.add(ROOT / 'pipeline/translate_pipeline.py', arcname='translate_pipeline.py')
    report = {'seeded':len(manifest),'body_jobs':len(records),'reused_exact_OK_bodies':reused,'body_only':True}
    (WORK / 'prepared.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
