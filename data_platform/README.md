# C01: синтетическая рекламная среда

Стадия: проектирование C01, Issue #3. Только синтетика, Python 3.11+, стандартная библиотека. Большой генератор (C02), рабочие ETL/ML baseline (C03), независимый grader (C04) здесь ещё не реализованы.

- [Сущности, поля, связи и бизнес-правила](docs/SCHEMA.md).
- [Seeds, алгоритмы, fixture и временное разбиение](docs/REPRODUCIBILITY.md).
- [Три учебных проекта и границы окружений](docs/PROJECTS.md).
- [Источники, версии и лицензии](docs/SOURCES.md).
- Машинные спецификации: `schemas/advertising.json`, `schemas/ctr_policy.json`, `projects/*/project.json`.
- `fixtures/smoke.json`: небольшой корректный пример, `fixtures/manifest.json`: размеры и SHA256.
- `validation.py`: проверки схем, связей, временных правил и явная проекция CTR-признаков.

Из корня репозитория (если Python доступен как `python3`, заменить `python`):

```sh
python -m data_platform.fixture --check
python -m unittest discover -s data_platform/tests -v
python -m unittest discover -s benchmark/tests -v
python -m unittest discover -s tests -v
```

Внешних Python-зависимостей нет; это явно зафиксировано в `dependencies.lock.json`. Не копировать весь каталог платформы в окружение агента. B создаёт отдельный учебный репозиторий по спискам файлов из спецификаций проектов. Итоговый gate обязан отдельно проверить изменённый код, отчёт, коммит, доверенный receipt и актуальный digest по общему v1-контракту.
