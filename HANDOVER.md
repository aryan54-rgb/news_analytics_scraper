# Handover — 2026-10-16

## Translated exports published — 2026-10-17 (latest)

- Refreshed `data/corpus/kumbh_corpus_translated.csv` (91,025 rows, originals retained) and the flat DB export `data/corpus/articles_translated.csv` (63,312 completed translation records, including historically translated junk).
- Published `data/datasets/`: 169 per-source CSVs, 84,521 usable articles, zero junk and duplicate URLs. Workbook `kumbh_articles.xlsx` includes the same 84,521 articles, including all 8,681 usable Pudhari rows. Four inherited gnews tabs have no usable rows and remain empty.
- Full CSV original-field reconciliation passed. All 84,521 workbook records and all 25 article columns were checked against the staged corpus, accounting for Excel numeric typing and its text limit. 26 workbook cells are marked truncated; corresponding CSV values are complete.
- English bodies and provenance/status/quality columns are now exported. Blank `headline_en` plus NEEDS_TRANSLATION clearly identifies unresolved headlines. Original Marathi headlines and bodies were preserved. No additional AWS or local GPU translation was run.
- Important newly discovered issue: 18,483 usable stored translations differ from the current cleaned source body. Their translations are retained but explicitly marked SOURCE_CHANGED and FLAG_SOURCE_CHANGED; they are not verified current matches. Samples include removal of publisher promotion text, but not all differences were classified. Do not queue these automatically or claim all source text is current.
- Current usable export statuses: 41,693 COMPLETED with matching source; 24,345 NOT_REQUIRED (English originals); 18,483 SOURCE_CHANGED. 5,179 headlines remain unresolved across the whole export (5,002 from job #2). 41,148 exported English-body fields contain at least some Devanagari; quality_flags uses a separate threshold.
- Backup of prior datasets/corpus exports: `data/archive/before_translated_exports_20261017-091537/`. Audit: `outputs/translation_refresh/report.json`.
- Reusable refresh stages: `pipeline/refresh_translated_exports.py`, `pipeline/make_xlsx.py --in ../../outputs/translation_refresh/kumbh_corpus_translated.csv --out outputs/translation_refresh/kumbh_articles.xlsx`, then `pipeline/publish_translated_exports.py`. The publisher verifies CSV and XLSX reconciliation before replacing outputs. These preserve the raw relabeled corpus and translation DB.
- The preferred artifact workbook exporter exhausted its 6 GB JavaScript heap on the full corpus. The existing openpyxl builder completed successfully with bundled dependencies. Workbook previews were rendered with the artifact tool; full output was verified using ZIP/XML. Outputs are ignored by Git because they contain publisher article text.

## Job #2 completed and imported — 2026-10-17 02:18 IST

- `kumbh-translate-20261017-001755` completed at 02:16:25 IST. All 6,034 results downloaded, valid JSON, unique IDs, and exactly matching the submitted set. All imported into `translation_corpus.sqlite`; 63,312 total COMPLETED, zero PENDING.
- Original 1,032 good English headlines were verified unchanged by the import. The other 5,002 headlines remain unresolved because Google rate-limited the retries. Body translation is complete; headline work is not.
- Results: `data/sagemaker/job2_preflight/translated.jsonl`. Validation/cost details: `data/sagemaker/job2_preflight/completion_report.json`. No previous job result was overwritten.
- Quality: 5,089 OK; 939 FLAG_DEV_REMAINING; 2 FLAG_DEV_REMAINING;FLAG_NUM_MISMATCH; 1 FLAG_LONG;FLAG_DEV_REMAINING; 3 FLAG_NUM_MISMATCH. Zero empty bodies. Any residual Devanagari occurs in 2,135 outputs; 942 cross the validator's threshold, so COMPLETED does not imply fully English or manually validated.
- Billable time: 2,926 seconds (48m46s), $1.3736 at $1.69/hour. Combined two-job compute: $8.9223. Storage, logs, taxes and other ancillary charges are separate and have not been reconciled to the invoice.
- No extra job or local GPU translation was launched. Completion monitor is being removed. Corpus/dataset CSVs and XLSX have not been regenerated from the translation DB; use the DB or downloaded JSONL for these new body translations.

## Latest update — 2026-10-17 00:48 IST (supersedes older status below)

- Both TV9 and Sarkarnama finished. Current corpus: 91,025 rows, 84,521 non-junk. Per-source CSVs were refreshed and verified to total 84,521; the XLSX was not regenerated.
- Pre-refresh corpus/dataset backup: `data/archive/pre_aws_ready_20261017-000759/`.
- User explicitly authorized proceeding promptly with SageMaker within the existing $10 total cap.
- Job #2 **launched**: `kumbh-translate-20261017-001755`, ap-south-1, created at 00:47:27 IST. Last observed state: InProgress / Pending (awaiting capacity).
- Exactly 6,034 new usable articles seeded; no junk or completed URLs queued. Translation DB backup: `data/sagemaker/job2_preflight/translation_corpus.before_job2.sqlite`. No exact reusable body matches were found, so all 6,034 bodies were submitted.
- Body-only input is enforced by the `body_only` record flag in `translate_job.py`. Headline repair runs independently; local GPU translation remains prohibited.
- AWS Pricing API verified Mumbai Training `ml.g5.xlarge` at $1.69/hour. One instance, 4,500-second runtime limit (75 minutes, $2.1125 nominal compute). This is a runtime limit, not a dollar billing cap; shutdown time, logs and storage are additional. Prior job's 16,080 billable seconds cost $7.5487 at this rate.
- Google retries were attempted for 5,002 unresolved headlines but the first 40 were all rate-limited; the retry worker stopped and is no longer running. Do not block body translation on those headlines or hammer Google. Preserve any good English headlines in the DB during body import.
- Input, code, final API config and eventual results are under `data/sagemaker/job2_preflight/`. S3 prefix: `s3://kumbh-translate-192663853075-aps1/kumbh-translate-20261017-001755/`. Checkpoint is `checkpoints/translated.jsonl` under that prefix; do not download the first job's root checkpoint.
- Heartbeat `track-sagemaker-kumbh-body-translation` checks every five minutes, reports phase changes/meaningful progress, and will download, validate and import this job's checkpoint on completion. It must report any remaining rows rather than launching another job automatically, then remove itself.
- AWS CLI accepted `ProfilerConfig={"DisableProfiler":true}`. Top-level `DisableProfiler` was rejected locally before submission and incurred no compute; do not reuse that invalid field.

Repo: `D:\ARYAN\news-analytics-app\my_scrper` (its own git repo). **Nothing has been committed yet.**
Goal: a news corpus about the **Nashik Kumbh Mela 2027**. Scope is this Kumbh, with background back to the 2015 Kumbh.
User decision: no Prayagraj-focused and no Hindi expansion.

## State right now

| Item | State |
|---|---|
| Scraping | Finished. No scrapers are running. |
| Corpus | `data/corpus/kumbh_corpus_relabeled.csv`: **83,621 rows** (impact 52,191 · core 16,056 · precedent 7,243 · junk 5,134 · weak 2,997) |
| Datasets | `data/datasets/`: 78,487 rows across 166 per-source CSVs (junk removed) |
| Translation DB | `data/state/translation_corpus.sqlite`: 25,338 COMPLETED and 31,940 PENDING |
| Local GPU translation | **Stopped** (PID 26132 killed). `data/sagemaker/local/translated.jsonl` holds **1,600 finished articles**, every line valid JSON. **They have not been imported into the DB yet.** |
| AWS quota poller | Stopped. |
| SageMaker quota | `ml.g5.xlarge for training job usage` = 1 in ap-south-1. Status **CASE_OPENED** (request `da618c374d8643c5b944e7b5cda1265b8NBsuyRU`, support case 179213003500924). Every other GPU quota is 0. |

The original target was 1 lakh articles. That is not achievable inside the user's scope. This has been explained to the user.

## Resume translation locally (GTX 1650, about 18 articles/min, about 28 h for the rest)

```bash
cd D:/ARYAN/news-analytics-app/my_scrper
TRANSLATE_OUT_DIR=data/sagemaker/local SM_CHANNEL_ARTICLES=data/sagemaker/local \
  python pipeline/sagemaker_translate/translate_job.py --batch-size 32 --block-articles 200 \
  > logs/translate_local_pooled.log 2> logs/translate_local_pooled.err.log
```

The job skips ids already in `translated.jsonl`, so it picks up where it stopped. Each block of 200 is appended to that file, so killing the job at any point loses at most one block.

To bank the results into the DB at any time:
`python pipeline/sagemaker_translate.py import data/sagemaker/local/translated.jsonl`

## SageMaker job launched — 2026-10-16 14:46 IST

- Quota: applied value is 1.0, even though the request still showed CASE_OPENED.
- 1,600 local results imported (30,340 still pending), then exported and uploaded.
- Job `kumbh-translate-20261016-1446`, ap-south-1, ml.g5.xlarge on-demand at $1.69/h.
  `MaxRuntimeInSeconds=18000` (5 h, at most about $8.45), because the user capped spend at $10.
  It waited about 50 min for capacity and started training at 15:36. The first blocks ran at about 114 articles/min, which puts the run at about 4.4 h.
- New bucket `kumbh-translate-192663853075-aps1`: `input/pending.jsonl`, `code/sourcedir.tar.gz`, `checkpoints/translated.jsonl`.
- New role `KumbhTranslateSageMakerRole`: inline policy scoped to that bucket, the ap-south-1 PyTorch ECR repo and logs.
  The trust policy only allows `training-job/kumbh-translate-*`.
  The old `AudioClassifierSageMakerTraining` role and the `audio-aiml-101010` bucket are both locked to us-east-2 and `audio-five-*`, so they cannot be used here.
- The image tag `pytorch-training:2.3.0-gpu-py311-cu121-ubuntu20.04-sagemaker` was verified to exist.
- **Git Bash trap:** set `MSYS_NO_PATHCONV=1` before `aws logs ... --log-group-name /aws/...`.
  Without it the path is rewritten to `C:/Program Files/Git/aws/...` and the call fails.
  Also set `PYTHONIOENCODING=utf-8`, or log text in Devanagari crashes the CLI with a charmap error.
- Once it finishes:
  `aws s3 cp s3://kumbh-translate-192663853075-aps1/checkpoints/translated.jsonl data/sagemaker/translated.jsonl`
  then `python pipeline/sagemaker_translate.py import`.
  Any rows it did not reach stay PENDING, so resume them locally.

**Result:** the job finished around 20:05 with status Completed. Billable time was 16,080 s, about $7.55.
All 30,340 articles were imported, so the translation DB now has 0 rows still PENDING.
Quality flags: 18,107 OK, 12,198 FLAG_DEV_REMAINING (40%, against the 27% seen locally), and 2 EMPTY_OUTPUT.
About $2.45 of the user's $10 cap is left for a second job that translates the new scrapes.
**The user's rule (clarified 2026-10-16): keep the scrapers' automatic Google headline/subheadline translation enabled. Use SageMaker for body translation; never use the local GPU. Preserve existing English headlines when exporting/importing SageMaker work.**

## New sources added 2026-10-16 (running or finished)

- `tv9marathi`: `news_sites_scraper.py`, monthly post sitemaps from 2018-10, with `/rashi-bhavishya/` skipped.
- `sarkarnama`: `esakal_scraper.py --site sarkarnama`, same CMS as esakal, from 2019.
- `dainikprabhat`: `wp_deep.py` into `kumbh_wp.sqlite`. Finished with 2,979 kept.
- Both new state files have been added to `build_corpus.SOURCES`.
- `build_corpus.py` now unescapes headlines, which fixes 168 headlines containing `&#8230;`-style entities.
- In `kumbh_terms._AMBIGUOUS_RE`, the Latin "kumbhar(e)" is now masked. 77 rows that were wrongly core move to impact or weak once relabelled.
- Next steps: build_corpus → relabel → add the new rows to the translation DB → SageMaker job #2, limited to the remaining budget.
- Probed and rejected:
  - Zee 24 Taas (403).
  - Lokshahi and Navarashtra (their sitemaps cover only months).
  - Wayback MT 2014–16 (about 1.8k URLs with no slugs).
  - dainikgomantak (Goa).

## When the quota is approved (SageMaker, about 2–4 h, under about $10)

1. Stop any local job. Import `data/sagemaker/local/translated.jsonl` as shown above.
2. Run `python pipeline/sagemaker_translate.py export`. This writes `data/sagemaker/pending.jsonl` and `sourcedir.tar.gz`.
3. Before every AWS CLI call, set `export AWS_SDK_UA_APP_ID=AWSSkill-SageMaker`.
   - Run `aws login` first; credentials last about 12 hours.
   - Account 192663853075, signed in as **root**. An IAM user is recommended.
   - Region ap-south-1.
4. Upload both files to S3. The existing bucket is `audio-aiml-101010`; a dedicated bucket can be created instead.
5. The execution role needs S3 access. The existing role `AudioClassifierSageMakerTraining` trusts SageMaker, but no managed policies were listed for it, so check it before relying on it.
6. Run `aws sagemaker create-training-job` with these settings:
   - Instance type `ml.g5.xlarge`.
   - A PyTorch GPU training DLC image, for example `763104351884.dkr.ecr.ap-south-1.amazonaws.com/pytorch-training:2.3.0-gpu-py311-cu121-ubuntu20.04-sagemaker`. **This tag has not been verified.**
   - Hyperparameters `sagemaker_program=translate_job.py` and `sagemaker_submit_directory=s3://…/sourcedir.tar.gz`.
   - Input channel `articles` pointing to the `pending.jsonl` location.
   - CheckpointConfig `S3Uri=s3://…/checkpoints/`. Output is written to `/opt/ml/checkpoints/translated.jsonl`.
   - A StoppingCondition of about 6 h.
7. Download `checkpoints/translated.jsonl`, then run `import` on it.
8. **Always confirm with the user before any billed or outward-facing AWS action.**

## Key files changed this session (all uncommitted)

- `scrapers/news_sites_scraper.py`: added sources `news18` (English), `lokmattimes` and `mt_archive` (MT monthly sitemaps from 2020; rows are labelled source `mt`).
- `scrapers/esakal_scraper.py`: `save_article` now uses UTF-8 `replace`. This fixes a surrogate crash on News18.
- `pipeline/build_corpus.py`: new state files added to SOURCES.
- `pipeline/export_datasets.py`: file names are sanitised. This fixes the `https:` file-name error on Windows.
- `pipeline/run_resume_refresh.py` and `pipeline/run_english_additions.py`: resume runners. Both are finished.
- `pipeline/sagemaker_translate.py` (export/import) and `pipeline/sagemaker_translate/` (`translate_job.py`, `requirements.txt`).

## Open issues and cautions

- **Outer repo:** `voice/scrape/webscrape.py` has an uncommitted working copy that was overwritten. It is about 150 lines of date-normalisation code, against 1,434 lines in HEAD. This was flagged and left untouched. Ask the user before restoring it.
- Divya Marathi is excluded: its robots.txt blocks AI crawlers.
- These sources were probed and found to have no useful seam:
  - Lokmat sitemap; its Nashik section is exhausted at about 1,500 links.
  - NIE and Deccan Herald (almost no Nashik coverage).
  - NDTV, The Hindu and Moneycontrol (403).
  - FPJ (sitemaps cover only about 6 months).
  - MT shards before 2020 (404).
  - Amar Ujala (Prayagraj-focused).
- The translation model leaves about 27% of articles flagged `FLAG_DEV_REMAINING` (some Devanagari left in the output). This is a model limitation.
- `C:\Users\personal\.claude\agents\haiku-scout.md` now uses `model: claude-haiku-5-5`. The old 3.5 ID returned a 404.
- Not yet discussed: what happens downstream after translation finishes (`export_english_new.py` and similar).
