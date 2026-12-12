"""Join current source rows to translations without changing the originals.

Writes staged CSVs and workbook input under outputs/translation_refresh.
Publication follows independent CSV/XLSX reconciliation.
"""
import argparse
import collections
import csv
import datetime
import hashlib
import html
import json
import re
import shutil
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'outputs/translation_refresh'
DEV = re.compile('[\u0900-\u097f]')
META = ['body_en', 'translation_status', 'quality_flags', 'translation_model',
        'translated_at', 'headline_translation_status', 'body_en_has_devanagari',
        'translation_source_matches']
COLS = ['headline', 'url', 'published', 'author', 'subheadline', 'story_id',
        'content_id', '', 'is_kumbh_related', 'relevance', 'published_iso',
        'body', 'body_chars', 'matched_keywords', 'dup_group',
        'headline_en', 'subheadline_en', *META]
WIDTHS = [62,46,15,18,52,22,22,3,9,11,12,70,10,30,10,62,52,
          70,22,36,44,28,27,25,26]


def normalized(text):
    return re.sub(r'\s+', ' ', html.unescape(text or '').strip()).lower()


def backup_exports():
    backup = ROOT / 'data/archive' / ('before_translated_exports_' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    backup.mkdir()
    shutil.copytree(ROOT / 'data/datasets', backup / 'datasets')
    for name in ('kumbh_corpus_translated.csv', 'articles_translated.csv'):
        path = ROOT / 'data/corpus' / name
        if path.exists():
            shutil.copy2(path, backup / name)
    print('Backup:', backup, flush=True)
    return backup


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--isolated', type=Path, help='Read and write in a private run directory')
    isolated = parser.parse_args().isolated
    csv.field_size_limit(10**9)
    work = isolated or WORK
    work.mkdir(exist_ok=True, parents=True)
    backup = None if isolated else backup_exports()
    src = (isolated or ROOT / 'data/corpus') / 'kumbh_corpus_relabeled.csv'
    stage = work / 'datasets'
    stage.mkdir(exist_ok=True)
    con = sqlite3.connect((ROOT / 'data/state/translation_corpus.sqlite').as_uri() + '?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    summary = collections.defaultdict(collections.Counter)
    statuses = collections.Counter()
    handles, writers, ndhandles, paths = {}, {}, {}, {}
    report = {'backup': str(backup), 'corpus_rows': 0, 'usable_rows': 0,
              'source_changed_translations': 0, 'excel_truncated_cells': 0}
    qa = [['headline_en', 'translation_status', 'headline_translation_status', 'quality_flags']]
    digest_original = hashlib.sha256()
    digest_joined = hashlib.sha256()
    with src.open(encoding='utf-8-sig', newline='') as original, (work / 'kumbh_corpus_translated.csv').open('w', encoding='utf-8-sig', newline='') as merged:
        reader = csv.DictReader(original)
        fields = list(reader.fieldnames) + [k for k in META if k not in reader.fieldnames]
        writer = csv.DictWriter(merged, fieldnames=fields)
        writer.writeheader()
        for row in reader:
            before = {k:row[k] for k in reader.fieldnames if k not in ('headline_en', 'subheadline_en')}
            digest_original.update(json.dumps(before, sort_keys=True, ensure_ascii=False).encode())
            trans = con.execute('SELECT headline_en,body_mr,body_en,translation_status,quality_flags,translation_model,translated_at FROM translations WHERE url=?', (row['url'].strip(),)).fetchone()
            native_body = not DEV.search(row.get('body') or '')
            current_head = row.get('headline_en') or ''
            if not current_head or DEV.search(current_head):
                current_head = trans['headline_en'] if trans else ''
            if not DEV.search(row.get('headline') or ''):
                row['headline_en'] = row.get('headline') or ''
                row['headline_translation_status'] = 'ORIGINAL_ENGLISH'
            elif current_head and not DEV.search(current_head):
                row['headline_en'] = current_head
                row['headline_translation_status'] = 'TRANSLATED'
            else:
                row['headline_en'] = ''
                row['headline_translation_status'] = 'NEEDS_TRANSLATION'
            if trans:
                same = normalized(row.get('body')) == normalized(trans['body_mr'])
                row.update(body_en=trans['body_en'] or '', translation_status=trans['translation_status'] or 'MISSING',
                           quality_flags=trans['quality_flags'] or '', translation_model=trans['translation_model'] or '',
                           translated_at=trans['translated_at'] or '', translation_source_matches='YES' if same else 'NO')
                if not same:
                    row['translation_status'] = 'SOURCE_CHANGED'
                    row['quality_flags'] = ';'.join(filter(None, [row['quality_flags'], 'FLAG_SOURCE_CHANGED']))
                    report['source_changed_translations'] += 1
            elif native_body:
                row.update(body_en=row.get('body') or '', translation_status='NOT_REQUIRED', quality_flags='ORIGINAL_ENGLISH',
                           translation_model='', translated_at='', translation_source_matches='NOT_APPLICABLE')
            else:
                row.update(body_en='', translation_status='MISSING', quality_flags='NEEDS_TRANSLATION',
                           translation_model='', translated_at='', translation_source_matches='NOT_APPLICABLE')
            row['body_en_has_devanagari'] = 'YES' if DEV.search(row['body_en']) else 'NO'
            writer.writerow(row)
            digest_joined.update(json.dumps({k:row[k] for k in before}, sort_keys=True, ensure_ascii=False).encode())
            report['corpus_rows'] += 1
            if row['relevance'] == 'junk':
                continue
            source = row['source']
            summary[source]['articles'] += 1
            summary[source][row['relevance']] += 1
            summary[source]['translated'] += row['translation_status'] == 'COMPLETED'
            summary[source]['native'] += row['translation_status'] == 'NOT_REQUIRED'
            summary[source]['unavailable'] += row['translation_status'] not in ('COMPLETED', 'NOT_REQUIRED')
            summary[source]['devanagari'] += row['body_en_has_devanagari'] == 'YES'
            summary[source]['headline_missing'] += row['headline_translation_status'] == 'NEEDS_TRANSLATION'
            statuses[row['translation_status']] += 1
            report['usable_rows'] += 1
            if source not in writers:
                safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', source)
                if safe.lower() in paths.values():
                    raise ValueError('Source filename collision: ' + source)
                paths[source] = safe.lower()
                handles[source] = (stage / f'kumbh_{safe}.csv').open('w', encoding='utf-8-sig', newline='')
                writers[source] = csv.DictWriter(handles[source], fieldnames=fields)
                writers[source].writeheader()
                if not isolated:
                    ndhandles[source] = (work / f'rows_{len(ndhandles)}.jsonl').open('w', encoding='utf-8')
            writers[source].writerow(row)
            if isolated:
                continue
            cells = []
            for key in COLS:
                value = row.get(key, '')
                if key in ('published', 'is_kumbh_related', 'body_chars'):
                    try:
                        value = int(value)
                    except (ValueError, TypeError):
                        pass
                if isinstance(value, str):
                    value = re.sub('[\x00-\x08\x0b\x0c\x0e-\x1f]', '', value)
                    if len(value) > 32767:
                        value = value[:32750] + '...[truncated]'
                        report['excel_truncated_cells'] += 1
                    if value.startswith('='):
                        value = "'" + value
                cells.append(value)
            ndhandles[source].write(json.dumps(cells, ensure_ascii=False) + '\n')
            if len(qa) < 5 and row['translation_status'] == 'COMPLETED' and row['headline_en']:
                qa.append([row['headline_en'][:100], row['translation_status'], row['headline_translation_status'], row['quality_flags']])
            if report['corpus_rows'] % 20000 == 0:
                print('Joined', report['corpus_rows'], 'rows', flush=True)
    for handle in [*handles.values(), *ndhandles.values()]:
        handle.close()
    if digest_original.digest() != digest_joined.digest():
        raise ValueError('Original data changed')
    if not isolated:
        write_manifest(work, summary, ndhandles, qa)
    else:
        del report['excel_truncated_cells'], report['backup']
    report.update(source_count=len(summary), usable_translation_statuses=dict(statuses),
                  usable_body_residual_script=sum(s['devanagari'] for s in summary.values()),
                  usable_headlines_unresolved=sum(s['headline_missing'] for s in summary.values()),
                  originals_verified_sha256=digest_joined.hexdigest())
    (work / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2), flush=True)


def write_manifest(work, summary, ndhandles, qa):
    order = sorted(summary, key=lambda k:(-summary[k]['articles'], k))
    keys = ['articles', 'core', 'impact', 'precedent', 'weak', 'junk', 'translated', 'native', 'unavailable', 'devanagari', 'headline_missing']
    matrix = [[source, *(summary[source][k] for k in keys)] for source in order]
    matrix.append(['TOTAL', *(sum(s[k] for s in summary.values()) for k in keys)])
    manifest = {'columns':COLS, 'widths':WIDTHS, 'summaryHeaders':['source','articles','core','impact','precedent','weak','junk','Bodies translated','English originals','Unavailable bodies','Residual script','Headlines unresolved'],
                'summary':matrix, 'sources':[{'source':s,'file':Path(ndhandles[s].name).name,'rows':summary[s]['articles']} for s in order], 'qaRows':qa}
    (work / 'workbook_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
