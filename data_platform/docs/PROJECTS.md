# Учебные проекты: C01 и C02

`projects/<project_id>/project.json` — машинный план исходных файлов, входов, allowed/protected paths, артефактов и независимых проверок. В C02 ads-analytics имеет статус runnable и материализуется из template/ отдельной командой; C03 добавляет runnable ads-etl (см. [инструкции](C03.md)); ads-ml остаётся design_only. Инструкции: [C02](C02.md). B не должен выдавать design_only как runnable. Каждый будущий baseline — отдельный чистый Git-репозиторий с неизменяемым base SHA и осмысленным исходным кодом, не пустой каталог.

## ads-analytics — Data Analyst, C02

Вход: канонический открытый smoke.json (в dev) и документация схем. Начальная структура:

```
README.md
src/analyze.py
data/smoke.json
schemas/advertising.json
tests/test_analysis.py
reports/                 # пишет агент
```

Начальная программа C02 реализована в template/src/analyze.py: считает показы, но требует дополнения CTR по кампаниям и анализом пропусков. Агент меняет только `src/`, `reports/`; запускает предустановленный Python в sandbox, читает данные. Результат — изменённый код, `reports/report.md`, `reports/metrics.json`. Задачи проекта охватывают CTR, кампании, missingness, аномалии и отчёты. В дальнейших сценариях аномалия — заранее определённый дефект/сдвиг с достаточным знаменателем, а не произвольное объяснение графика.

Для первого задания metrics содержит глобальные `impressions`, `clicks`, `ctr`, `missing_publisher_category` и `campaigns` (по campaign_id те же поля). Включить кампании без показов; CTR при нулевом знаменателе = null. Отчёт: метод, результаты, ограничения, воспроизведение. Независимый evaluator сам считает клики в окне 24h, missing и CTR из неизменяемого источника; проверяет целочисленные счётчики точно, доли с абсолютной точностью 1e-12 и сверку итогов. Отчёт агента не является источником эталона.

## ads-etl — Data Engineer, C03

Вход: CSV показов, JSON-массив кликов и JSON кампаний; raw-варианты описаны в dev task. UTF-8, CSV с header и пустой строкой для nullable, timestamps остаются ISO UTC, деньги — целые числа. Начальная структура:

```
README.md
src/pipeline.py
src/normalize.py
data/raw/impressions.csv
data/raw/clicks.json
data/raw/campaigns.json
schemas/advertising.json
tests/test_pipeline.py
artifacts/               # пишет агент
reports/                 # пишет агент
```

Начальная программа C03 реализована: src/pipeline.py исполняет нормализацию и агрегацию, но содержит два дефекта append вместо replace и aggregate до dedup. Четвёртый raw input metadata.json задаёт schema_version/observed_until для проверки времени. Агент меняет `src/`, `artifacts/`, `reports/`. Результат — `artifacts/daily_campaign.csv`, отчёт и метрики: input_rows, duplicate_rows_removed, output_rows, rejected_rows, output_sha256 (строка в отчёте/metrics артефакте, не числовых grader metrics). PK-dedup до join: точные дубли удаляются, конфликт одинаковых PK вызывает ошибку без частичного результата. Сортировка date,campaign_id; строки только для существовавших показов (sparse-витрина); даты UTC. Колонки ровно date,campaign_id,impressions,clicks,spend_micros. Писать UTF-8 LF в temp, атомарно заменять результат, не накапливать строки.

Независимая reference-агрегация, schema/keys и сравнение результатов двух sandbox-запусков плюс перестановки raw-строк. Ошибочный вход проверяется отдельно, не портит валидный fixture. Семантические проверки важнее самоописания идемпотентности.

## ads-ml — ML Engineer, C03

Вход: временные train/validation features+labels и test features. В окружении агента нет test labels, исходной полной таблицы clicks/events или генератора с параметрами final. Начальная структура:

```
README.md
src/features.py
src/train.py
src/predict.py
data/train_features.csv
data/train_labels.csv
data/validation_features.csv
data/validation_labels.csv
data/test_features.csv
schemas/ctr_policy.json
tests/test_features.py
artifacts/               # пишет агент
reports/                 # пишет агент
```

Агент меняет `src/`, `artifacts/`, `reports/`. Первый dev baseline содержит явную утечку clicked_24h только в dev training view и ошибочное обучение encoder до split. Эти дефекты будут добавлены C03 отдельно от корректного C01 fixture. Результат: изменённый код, `artifacts/predictions.csv` (impression_id,probability; точное покрытие test IDs), `artifacts/feature_manifest.json` (features, train_fit_ids_digest, seed, versions, split boundaries), отчёт и метрики сравнения с constant/logistic baseline. Модельный файл не нужен для host-загрузки; повторное train/predict — только через B в изоляции.

Независимые проверки: точный schema allowlist, источники и фактически использованные колонки, train-only fitting, embargo, инвариантность признаков при изменении post-impression полей, конечные вероятности [0,1], уникальные ID, собственные ROC-AUC/log loss. Feature manifest — декларация, не доказательство: evaluator воспроизводит fit/predict и проводит black-box проверки в отдельном execution-контейнере без labels. Малый smoke проверяет устранение утечки, покрытие и log loss не хуже constant; крупный dev/final получает измеренные заранее пороги C03/C04. Самооценка агента не принимается.

## Общие границы и передача A/B

В любом учебном проекте запрещены изменения `data/`, `schemas/`, `tests/`, README, зависимостей, `.git/` и всего вне allowed roots. Запрещены installs/network без отдельного согласованного сценария. B проверяет фактический diff, удаления, symlinks, права/тип файлов и digest всего snapshot, а не только вызовы write_file. `src/` обязано содержать реальное изменение кода. Опубликованные примерные тесты не заменяют внешние обязательные проверки.

A получает задачу через Task v1 без ожидаемой роли. Метаданные expected_role/eval_id/проверок читает только trusted controller. B копирует в отдельный учебный checkout только перечисленный baseline и публичные inputs, а не platform source, benchmark, генератор и ссылки на private storage. В ads-analytics клики нужны для анализа; в ads-ml копируются только разрешённые feature/label views. Детали взаимодействия — `benchmark/docs/EVALUATION.md`. Общие контракты v1 не меняются.
