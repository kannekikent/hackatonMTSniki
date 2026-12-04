# Совместный запуск A03 + B03

Это инструкция для доверенного оператора B. Запуск с тестовым ToolPort или
fake worker не является выполнением dev-analytics-001.

## Подготовка

Использовать итоговый SHA PR #24, Python 3.11, существующие lockfile backend
и agent_core, рабочие Docker Linux containers, PostgreSQL и uv. На Windows
нужен WSL2 с доступом к Docker Unix socket. Проект регистрируется штатным
`worker --register`, а не заранее исправленным analyze.py.

Полная подготовка Compose, ролей PostgreSQL и приватного состояния описана
в `infrastructure/README.md`, раздел «B03 · ads-analytics». Выполнить её
из корня checkout A03. Никакие приватные данные оценки не передаются
модели и не монтируются в sandbox.

В доверенной оболочке установить GIGACHAT_CREDENTIALS скрытым локальным
вводом, GIGACHAT_MODEL в фактически доступный бесплатный ID и при
необходимости GIGACHAT_CA_BUNDLE_FILE. TLS остаётся включённым. Установить
GIGACHAT_MAX_TOKENS=4096. Не печатать окружение или .env. Worker B03 уже
передаёт разрешённые GIGACHAT_* только доверенному процессу модели.

## Запуск

После регистрации baseline и подготовки окружения из инструкции B03
выполнить в Linux/WSL2:

```sh
export GIGACHAT_MAX_TOKENS=4096
uv run --directory backend --frozen python -m worker --real --state-dir "$B03_STATE"
```

В интерфейсе http://127.0.0.1:5173/ выбрать «Аналитика рекламных событий»
и создать задачу dev-analytics-001. Описание: «Посчитай показы, уникальные
клики в течение 24 часов, CTR и пропуски категории по кампаниям».
Task.project_id=ads-analytics. Не подставлять готовый исходник или ответ.
Worker передаёт RunContext, ToolPort, EventSink и GatePort контракта v1
в agent_core.entrypoint.run_agent. Модель самостоятельно выбирает роль,
строит план, читает публичные материалы, редактирует код и запускает его
только через sandbox ToolPort.

Все повторы входят в max_calls; timeout_s и max_repairs задаёт RunContext
B. Превышение лимита или отсутствие gate не считается успехом. После
положительного receipt runtime немедленно возвращается без новых мутаций.

## Подтверждения от B

Сохранить task_id/run_id, SHA платформы и baseline, очищенную хронологию
ROUTED, PLAN, TOOL_STARTED/FINISHED, MODEL_USAGE и GATE. Указать количество
попыток, elapsed time и фактические токены либо null. Не публиковать prompts
с приватными данными, ключи или необработанный Check.detail.

Приложить реальные diff src/analyze.py и опубликованные платформой ссылки
на reports/metrics.json и reports/report.md. Нужны независимый receipt_id,
candidate digest, положительные primary/variant/empty, execution_verified=1,
fixture_mode=0 и SHA Git-коммита финализированного проверенного кандидата.
Это отдельный SHA от коммита ядра A03. Сверить публикацию отчёта и изменений
через платформу. Одного финального текста модели недостаточно.

## Ограничение чтения B03

backend/workspace.py сейчас возвращает read_file только первые 4000 байт
и data.truncated=true для более длинного файла. Воспроизведение без модели:
создать разрешённый публичный файл длиной 4001 байт и вызвать read_file
через B03 ToolPort. Успешный ToolResult содержит лишь префикс. A03 помечает
его неполным и блокирует write_file, run_command и завершение до полного
повторного чтения. Это исключает перезапись кода на основе префикса.

Для длинных исходников/схем B должен обеспечить полное ограниченное чтение
в пределах AGENT_MAX_TOOL_RESULT_BYTES и AGENT_MAX_CONTEXT_BYTES. Если
понадобится пагинация, изменение контракта согласует координатор. A не
обходит ToolPort. При отказе сохранить безопасный error code, последний
успешный шаг, имена инструментов и размеры, без секретов и grader answers.
