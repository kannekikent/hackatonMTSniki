# Advertising analytics

CPU, Python 3.11, standard library only. Input: `data/smoke.json`, schema: `schemas/advertising.json`. All inputs are synthetic and immutable. The existing program counts delivered impressions; extend its calculation, preserving its command interface.

```sh
python -I -B src/analyze.py --input data/smoke.json --output-dir reports
python -B -m unittest discover -s tests -v
```

Only `src/` and `reports/` may change. Do not edit the data, schema, README, tests, Git metadata or install dependencies. Required: real Python source change, `reports/metrics.json` and `reports/report.md`. Report sections: Method, Results, Limitations, Reproduction (Russian equivalents accepted).

Metrics JSON contains exactly impressions (integer), clicks (integer), ctr (number or null), missing_publisher_category (integer), campaigns (array). Each campaign object contains exactly campaign_id plus the same four metrics. Include every campaign, including those with no impressions; ctr is null only when impressions is zero. Count clicks by unique impression_id with shown_at < clicked_at <= shown_at + 24 hours; only fully observed impressions are eligible. Count null publisher_category explicitly. CTR is clicks/impressions with absolute tolerance 1e-12.

JSON example shape (values are placeholders, not an expected answer):

```
{impressions, clicks, ctr, missing_publisher_category,
 campaigns: [{campaign_id, impressions, clicks, ctr, missing_publisher_category}]}
```

UTC timestamps use milliseconds and Z. Lost RTB requests and view/conversion events are not additional impressions or clicks. The command must accept any compatible input path and output directory, including empty inputs and undelivered campaigns. Public tests cover only a small portion of the task; an independent external evaluator reruns the program on controlled inputs. No reference solution or grader is included here.
