# C01: открытые задания и проект независимой оценки

Статус: **design_only**, не запускать как готовый benchmark. `tasks/dev.json` содержит три открытых проекта отладочных заданий: dev-analytics-001, dev-etl-001, dev-ml-001. Поля каждой записи описывают задачу, роль для trusted evaluator, начальное состояние, разрешённые пути, ожидаемые артефакты и независимые проверки. Исходные учебные программы появятся C02/C03; рабочий `benchmark/grader.py` с CLI — C04.

- [Протокол, безопасность, измерения и интерфейс v1](docs/EVALUATION.md).
- [Расширение до 15 dev + минимум 15 final](docs/TASK_PLAN.md).
- `evaluation_policy.json`: машинная декларация границ, не механизм изоляции.
- `specs.py`: проверка открытых спецификаций, проекция Task v1, проверка формы JSON grader result. Он не исполняет candidate и не выдаёт доверенные receipts.

```sh
python -m unittest discover -s benchmark/tests -v
python -c 'from benchmark.specs import load_catalog, validate_catalog; validate_catalog(load_catalog())'
```

Внешние зависимости отсутствуют; общий для C01 список — `data_platform/dependencies.lock.json`. Hidden final manifest, ответы, labels, проверки и будущие результаты не находятся здесь и не должны попадать в agent-visible checkout. Сейчас final набор ещё не создан. Тесты C01 проверяют соглашения хранения/форматы, но не доказывают работающую контейнерную изоляцию; её предоставляет B с интеграционными тестами до C04.
