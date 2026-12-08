"""Reconcile the staged translated CSVs and workbook, then publish atomically."""
import collections
import csv
import hashlib
import json
import re
import shutil
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'outputs/translation_refresh'
NS = {'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
COLS = ['headline','url','published','author','subheadline','story_id','content_id','',
        'is_kumbh_related','relevance','published_iso','body','body_chars','matched_keywords',
        'dup_group','headline_en','subheadline_en','body_en','translation_status','quality_flags',
        'translation_model','translated_at','headline_translation_status','body_en_has_devanagari',
        'translation_source_matches']


def clean(value):
    text = str(value or '')
    if text.isdigit() and len(text) < 18:
        return int(text)
    text = re.sub('[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text)
    if len(text) > 32767:
        text = text[:32767-15] + '…[truncated]'
    return text


def digest(values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def cells(row):
    result = {}
    for c in row.findall('s:c', NS):
        if c.find('s:f', NS) is not None:
            raise ValueError('Unexpected formula in article data: ' + c.attrib['r'])
        value = c.findtext('s:v', default='', namespaces=NS)
        if c.get('t') == 'inlineStr':
            value = ''.join(t.text or '' for t in c.findall('s:is/s:t', NS))
        elif c.get('t') == 'n' and value:
            value = int(value)
        elif c.get('t') == 'e':
            raise ValueError('Excel error: ' + value)
        result[re.sub('[0-9]', '', c.attrib['r'])] = value
    return result


def col(n):
    text = ''
    while n:
        n, mod = divmod(n-1, 26)
        text = chr(65+mod) + text
    return text


def main():
    csv.field_size_limit(10**9)
    report = json.loads((WORK / 'report.json').read_text())
    expected, expected_csv, counts = {}, {}, collections.Counter()
    with (WORK / 'kumbh_corpus_translated.csv').open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        csv_keys = sorted(reader.fieldnames)
        for r in reader:
            if r['relevance'] == 'junk':
                continue
            values = [clean(r.get(k, '')) for k in COLS]
            expected[r['url']] = (r['source'], digest(values))
            expected_csv[r['url']] = digest([r[k] for k in csv_keys])
            counts[r['source']] += 1
    csv_observed = set()
    for path in (WORK / 'datasets').glob('*.csv'):
        with path.open(encoding='utf-8-sig', newline='') as f:
            for row in csv.DictReader(f):
                url = row['url']
                assert url in expected_csv and url not in csv_observed
                assert row['relevance'] != 'junk'
                assert digest([row[k] for k in csv_keys]) == expected_csv[url]
                csv_observed.add(url)
    assert csv_observed == set(expected_csv)
    report['csv_verification'] = {'rows':len(csv_observed), 'sources':len(counts),
                                  'unique_urls':len(csv_observed), 'all_fields_match_merged_corpus':True,
                                  'junk_rows':0, 'originals_preserved':bool(report['originals_verified_sha256'])}
    print('Expected XLSX records:', len(expected), flush=True)
    observed, sheets, empty_sheets = set(), {}, []
    source_counts = collections.Counter()
    with zipfile.ZipFile(WORK / 'kumbh_articles.xlsx') as archive:
        assert archive.testzip() is None, 'Corrupt workbook ZIP'
        workbook = ET.fromstring(archive.read('xl/workbook.xml'))
        sheet_list = workbook.findall('s:sheets/s:sheet', NS)
        assert len(sheet_list) >= len(counts)+1
        summary_total = None
        for index, sheet in enumerate(sheet_list, 1):
            path = f'xl/worksheets/sheet{index}.xml'
            nrows = 0
            one_source = set()
            with archive.open(path) as stream:
                for event, elem in ET.iterparse(stream, events=['end']):
                    if elem.tag != '{'+NS['s']+'}row':
                        continue
                    values = cells(elem)
                    if sheet.attrib['name'] == 'Summary':
                        if values.get('A') == 'TOTAL':
                            summary_total = values.get('B')
                        elem.clear()
                        continue
                    if nrows == 0:
                        assert [values.get(col(i+1), '') for i in range(len(COLS))] == COLS
                    else:
                        url = values.get('B')
                        assert url in expected and url not in observed, 'Unexpected/duplicate workbook URL'
                        source, fingerprint = expected[url]
                        actual = [values.get(col(i+1), '') for i in range(len(COLS))]
                        assert digest(actual) == fingerprint, f'Workbook values differ: {url}'
                        observed.add(url)
                        source_counts[source] += 1
                        one_source.add(source)
                    nrows += 1
                    elem.clear()
            if sheet.attrib['name'] != 'Summary':
                if nrows == 1:
                    empty_sheets.append(sheet.attrib['name'])
                else:
                    assert len(one_source) == 1
                    sheets[sheet.attrib['name']] = nrows-1
            if index % 20 == 0:
                print('Validated', index, 'sheets;', len(observed), 'article rows', flush=True)
        assert observed == set(expected)
        assert source_counts == counts
        assert summary_total == len(expected) == 84521
    print('Workbook row-by-row reconciliation passed.', flush=True)
    # Also refresh the flat translation-DB export used by the original pipeline.
    con = sqlite3.connect((ROOT / 'data/state/translation_corpus.sqlite').as_uri()+'?mode=ro', uri=True)
    fields = ['article_id','publisher','url','published_date','headline_mr','headline_en',
              'body_mr','body_en','translation_status','translation_model','translated_at','quality_flags']
    with (WORK / 'articles_translated.csv').open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        writer.writerows(con.execute('SELECT '+','.join(fields)+' FROM translations ORDER BY rowid'))
    targets = [(WORK / 'kumbh_corpus_translated.csv', ROOT / 'data/corpus/kumbh_corpus_translated.csv'),
               (WORK / 'articles_translated.csv', ROOT / 'data/corpus/articles_translated.csv'),
               (WORK / 'kumbh_articles.xlsx', ROOT / 'data/datasets/kumbh_articles.xlsx')]
    targets.extend((p, ROOT / 'data/datasets' / p.name) for p in (WORK / 'datasets').iterdir() if p.is_file())
    for source, dest in targets:
        temporary = dest.with_name(dest.name+'.refresh.tmp')
        shutil.copy2(source, temporary)
        temporary.replace(dest)
    report['workbook_verification'] = {'rows':len(observed),'publishers':len(sheets),'summary_total':summary_total,
                                       'all_article_cells_match_csv':True,'junk_rows':0,
                                       'empty_publisher_tabs':empty_sheets}
    report['published'] = True
    report['workbook_writer'] = 'existing openpyxl pipeline; preferred artifact exporter hit a 6 GB heap limit'
    (WORK / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    main()
