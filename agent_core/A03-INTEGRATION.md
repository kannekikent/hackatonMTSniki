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

## Повтор COORD-07 с A03-FIX и B04

Повтор выполняет координатор на подготовленном стенде COORD-07. Устанавливать
Docker на компьютер A не требуется. В отдельном интеграционном checkout
получить актуальные refs, объединить итоговый A03-FIX из существующего PR #24
и B04 из PR #27 (проверенная база cebcdcac0374d7ada4aa9cb6f193b1d4f84580e4).
Не включать B05 и готовый кандидат. Зафиксировать merge SHA/tree и чистый status.
Пересобрать trusted worker image из этого снимка с существующими frozen
lockfiles, чтобы /srv/platform содержал новый runtime, а не образ COORD-07.
Существующие DB-пароли/тома и приватное состояние сохранить; не делать down -v.
Передать credentials в tmpfs штатным локальным способом оператора. Не менять
ExecutionPolicy, TLS, sandbox mounts, gate или expected answers.

В свежей задаче использовать зарегистрированный неизменённый baseline и
прежнее публичное описание dev-analytics-001. Запустить тот же штатный worker
--real --once, не fixture. GIGACHAT_MAX_TOKENS=4096, модель/CA из COORD-07.
max_calls=30, timeout_s=1200, max_repairs=2 сохраняются. Probe повторять десятки
раз не требуется. Синхронный ToolPort остаётся под timeout/cancellation B.

Ожидаемая хронология до gate: ROUTED analyst; initial PLAN; успешное полное
чтение README.md, schemas/advertising.json, src/analyze.py, tests/test_analysis.py;
bounded sample data/smoke.json; implementation PLAN; модельный write_file;
успешные analyze и unittest с cwd="." и exit_code=0 после последней правки;
полное чтение reports/metrics.json и reports/report.md; GATE. После source edit
оба command proof аннулируются. При отрицательном gate требуется повторная
верификация. Неуспешная одинаковая команда не повторяется бесконечно.

### Формат B04

read_file({path, offset?, limit?}): offset/limit — целые UTF-8 bytes, offset>=0,
limit=1..7000. Legacy {path} принимается. Ответ ToolResult.data содержит
offset, next_offset (целое либо null), total_bytes, truncated. A запрашивает
<=7000 для полных документов/кода, <=1024 для dataset samples и проверяет
точное совпадение next_offset с offset+числом полученных UTF-8 байт. Пропуск,
перекрытие, неверные метаданные и усечённый конверт не дают full-read proof.
Один исходник/документ ограничен 32768 байтами. Суммарные dataset samples
ограничены 8192 байтами, не накапливается весь 135535-byte input. Runtime
помечает input sample как complete_file=false; это не снимает защиту кода.

run_command({argv,cwd,timeout_s}): cwd строго ".". Поддерживаются существующие
public analyzer/unittest argv B04 с python/python3 и разрешёнными -I/-B.
ToolResult.ok=true должен сопровождаться exit_code=0. Новых команд, прав,
зависимостей или общих dataclass-контрактов A не добавляет. Формат сверён
с реализацией B04, явное подтверждение B запрошено в PR #24.

При отказе сохранить безопасные tool args/error/exit_code и unverified diff
до удаления workspace. Не передавать модели приватные grader detail или
эталонные значения. Все доказательства приёмки из раздела выше остаются
обязательными. Без положительного реального receipt/commit/publishing
успех продукта не заявляется, PR остаётся Draft.

## Повтор после COORD-09 / A03-RUNTIME-FIX

Использовать итоговый SHA существующего PR #24 и совместимый B04 из
стенда координатора (в COORD-09 — e3e0525993107d2e465d2b276bbc95abe1c7b528).
Зафиксировать интеграционный SHA/tree, пересобрать trusted worker, проверить
новые agent_core/runtime/recovery.py и agents/analyst/discovery_probe.py
внутри образа. Окружение VM, baseline, Docker/PostgreSQL и независимый gate
сохранить. Выполнить одну свежую задачу штатным --real --once, с прежними
max_calls=30 / timeout_s=1200 / max_repairs=2, без готового решения.

Перед запуском B следует сохранить data.runtime ERROR по формату
RUNTIME_PROTOCOL.md (включая discovery_step_required) и исходный fixed
AgentOutcome.error. Старый B может отобразить их как agent_failed и потерять
диагностику. Это отдельное изменение B, A его не вносит.

После первого успешного инструмента A направляет обязательные read_file;
необязательные offset/limit по умолчанию берутся из проверенного coverage
только текущего файла. Explicit ошибочные параметры не заменяются. После
полного исследования модель вызывает внутреннюю submit_implementation_plan:
она валидируется A и не dispatch'ится в B. Реальных write_file/run_command
это не заменяет. План структурно проверяется, его содержательность и качество
будущего кода не гарантируются этим контролем.

Последний настоящий read-only protocol подтвердил list_files(src), четыре
полных обязательных файла, их доставку модели, input sample 1024 байта и
план после исследования: 8 модельных запросов, 20107 токенов, 3.360 с,
0 corrections. product_e2e=false, AgentOutcome.succeeded=false. План в этом
прогоне был общим, это ограничение нужно учитывать в настоящем E2E.
Полные критерии gate/candidate/publishing выше остаются обязательными.


## Повтор после A03-EXECUTION-FIX

Использовать новый SHA PR24, актуальный main с B04/B05 и пересобранный worker.
Задать Ultra/base URL по README, без monkeypatch. max_calls30/timeout1200/max_repairs2.
Проверить автоматические команды после source write, обязательный repair при public
failure, отсутствие baseline execution после rejected source. Тест COORD-11 минимальных
impressions остаётся публичным: модель должна исправить собственный код, готовое решение
A не предоставляет. Требования independent gate, receipt/digest, artifacts, candidate
commit, execution_verified1/fixture_mode0 и publishing остаются обязательными.
