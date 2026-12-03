# Синтетическая рекламная среда C01–C03

Только синтетика, Python 3.11, CPU, стандартная библиотека. Принятые схемы и байты fixture C01 сохранены. C02 добавляет настраиваемый генератор, рабочий baseline ads-analytics и материализацию отдельного учебного Git-репозитория. C03 добавляет runnable ads-etl и task-bound независимую оценку. ML остаётся design_only.

- [C02: запуск, generator, materialization и интеграция A/B](docs/C02.md).
- [C03: ETL, доказательства исполнения и передача A/B](docs/C03.md).
- [Сущности, поля, связи](docs/SCHEMA.md), [C01 seeds и временные окна](docs/REPRODUCIBILITY.md).
- [Проекты](docs/PROJECTS.md), [источники и лицензии](docs/SOURCES.md).
- schemas/advertising.json, schemas/ctr_policy.json: принятые машинные схемы C01.
- fixture.py, fixtures/smoke.json, fixtures/manifest.json: неизменённый C01 fixture.
- generator.py, fixtures/c02-smoke-manifest.json: configurable generator и компактный checksum manifest.
- projects/ads-analytics/project.json и template/: runnable baseline и политика разрешённых путей.

Из корня платформы (Python 3.11):

```sh
python -B -m data_platform.fixture --check
python -B -m data_platform.generator --mode demo --output-dir /absolute/new/demo
python -B -m data_platform.materialize --destination /absolute/new/ads-analytics --evaluation-dir /absolute/new/analytics-eval
python -B -m unittest discover -s data_platform/tests -v
python -B -m unittest discover -s benchmark/tests -v
python -B -m unittest discover -s tests -v
```

Родительские директории materialize должны существовать; оба новых каталога — вне платформы и вне друг друга. Для demo передать --dataset /absolute/new/demo/dataset.json. Не копировать весь data_platform/ или benchmark/ в окружение агента. Проверки программы кандидата — только в sandbox B; benchmark.grader сам её не запускает. Успех тестов fixtures не является запуском реального агента.
