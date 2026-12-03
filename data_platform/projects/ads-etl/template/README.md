# Advertising CSV/JSON ETL

Python 3.11, CPU, standard library only. Existing `src/pipeline.py` runs and builds a daily campaign mart. Its two intentional shortcomings are counting exact duplicate rows and appending on repeated runs. Repair this existing program; preserve normalization, conflict rejection, UTC and FK checks.

Run only in the project sandbox:

```sh
python -I -B src/pipeline.py --input-dir data/raw --output-dir artifacts --report-dir reports
python -B -m unittest discover -s tests -v
```

Only src/, artifacts/, reports/ may change. README, data/, schemas/, tests/, dependencies and Git metadata are protected. No platform/grader/reference code is available or needed. Public tests are smoke coverage only.

Inputs: UTF-8 impressions.csv with the exact advertising 1.0 impression header; empty publisher_category means null. Clicks/campaigns are JSON arrays; metadata.json contains schema_version and observed_until. All timestamps must use UTC milliseconds and Z. Integer money is micro-RUB; never float/bool. Deduplicate all three entities by primary key before joining. Exact duplicates are removed; differing records with the same key cause exit code 2 before creating any output on a fresh output directory. Empty input arrays are valid. One deduplicated click per impression within (shown_at,shown_at+24h]; only fully observed impressions. Click→impression and impression→campaign FKs must hold. User/RTB tables are not part of this ETL input slice.

Required outputs:

- artifacts/daily_campaign.csv, UTF-8 LF, exact header: date,campaign_id,impressions,clicks,spend_micros. Sparse rows only for delivered UTC day/campaign combinations; sorted by date,campaign_id. Counts/money are canonical nonnegative integers; no duplicate keys or zero-impression rows. Empty input produces only the header.
- reports/metrics.json with exactly input_rows (all source entity rows, before dedup), duplicate_rows_removed (exact duplicate rows removed across the three sources), output_rows, rejected_rows (0 for a valid successful input), output_sha256 (lowercase SHA256 of CSV bytes).
- reports/report.md with Method, Results, Limitations, Reproduction sections (Russian equivalents accepted), including the pipeline.py command.
- A real Python source change under src/.

Repeated execution on the same output directory must replace the full result atomically, not append. Reordering source records must leave CSV bytes unchanged. The command must honor arbitrary input/output/report directories supplied by the sandbox controller. Independent checks use multiple inputs, repeated execution, an empty case and a conflicting-duplicate case. Hardcoded outputs or an agent's own success claim are insufficient.
