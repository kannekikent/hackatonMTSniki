# MTS Digital ML Team — стартовый репозиторий

Репозиторий: https://github.com/kannekikent/hackatonMTSniki (исходное название: hackatonMTSniki).
Версия архитектуры 0.1. Это проверяемый стартовый комплект, не готовый MVP. Срок — 14 календарных дней, с 1 по 14 декабря 2026 года. A — `lit-kostyan`, Agent Core; B — `flidwsws`, Full Stack & Infrastructure; C — `duckl1ngg`, Data Science & Benchmark. Все три разработчика используют Codex. Владелец `kannekikent` координирует и принимает результаты, не участвует в программировании.

## Начало работы
1. Владелец читает `docs/BOOTSTRAP.md`, проверяет публикацию стартового комплекта в существующем репозитории и вручную настраивает командную работу.
2. Все читают `AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/CONTRACTS.md`, `docs/REQUIREMENTS.md`, `CONTRIBUTING.md`.
3. Передать каждому только его файл `docs/tasks/A.md`, `B.md` или `C.md` вместе со ссылкой на репозиторий. `docs/ROADMAP.md` — зависимости и сроки.
4. Python 3.11 (целевой), Git, Docker Engine/Desktop, Node 22 LTS (B). На Windows предпочтительно WSL2. В корне выполнить `python -m unittest discover -s tests -v`. Этот тестовый комплект не требует API или пакетов.
5. A выполняет GigaChat spike, B — запуск шаблона, C — подготовку схемы и контрольных задач. Решение по SDK фиксирует владелец до A02. Эти задачи не входят в INIT-01.

## Что есть сейчас
A01/A02/B01/B02/C01/C02 приняты и объединены: официальный SDK gateway и bounded runtime, локальные API/UI/PostgreSQL/очередь, генератор и Analyst template с независимым data-only grader. Настоящие ToolPort/Sandbox/adapter/trusted finalization и специализированный Analyst — третья волна A03/B03; полного E2E пока нет. Текущее состояние и SHA — в [PROJECT_STATE.md](PROJECT_STATE.md), [матрица третьей волны](docs/WAVE3_INTEGRATION.md), решение — [ADR-002](docs/decisions/002-runtime.md), запуск платформы — [infrastructure/README.md](infrastructure/README.md).

Следующий milestone — настоящий Data Analyst к предзащите 5 декабря 2026: [integration checklist](docs/INTEGRATION_CHECKLIST.md). Команды CI и ограничения — [CI.md](docs/CI.md).

## Источники и ограничения
`docs/SOURCES.md`: официальные документы, кандидаты на переиспользование, лицензии и gate. Не коммитить ключи. Реальные данные не используются. Бесплатный API разрешён только при соответствии условиям провайдера и хакатона.
