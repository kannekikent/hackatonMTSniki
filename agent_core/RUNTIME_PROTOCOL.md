# Production protocol после COORD-09

Routing из 9075961 не изменён. COORD-09 доказал сбой после третьего provider
ответа и до dispatch, но raw response и исходный код не сохранились. Нельзя
объявлять конкретный unknown_tool/path/empty response причиной того run.
Исправление покрывает эти подтверждённые уязвимые ветви поведения runtime.

## Ответы и история

SDK ValidationError/JSONDecodeError нормализуются в invalid_model_response
без exception body. Native arguments декодируются в object, неизвестный
finish_reason не принимается. Отказ/обрезание, output/context limit, auth,
timeout и отмена не превращаются в успешные ответы.

Результат фактически вызванного инструмента, включая ToolResult.ok=false,
следует за соответствующим assistant.function_call в сообщении function.
functions_state_id сохраняется. Ошибочный запрос, отклонённый до dispatch,
не добавляется как недопустимый native call: модель получает безопасный
текстовый envelope с исходным fixed code, подсказкой и доступными функциями.
Это исключает неизвестную функцию/нарушенную схему в истории продолжения.

Для implementation plan сохраняются определения функций истории, но
named submit_implementation_plan требует структурированные steps. Это
внутреннее решение, как routing: после валидации в историю добавляется
канонический assistant JSON, без orphan function_call. План не передаётся
ToolPort. Проектные вызовы вместо плана отклоняются с bounded feedback.
Совместимый текстовый JSON также валидируется. Все ограничения исследования, AST, cwd,
пагинации, source revision, public commands, artifacts и gate сохранены.

## Ограниченная коррекция

Пустой/некорректный декодированный ответ, неизвестный/недоступный инструмент,
неверные аргументы/путь возвращают модели фиксированную понятную подсказку.
Запрос до проверки не попадает в ToolPort. Protected path/write roots и
read-only запреты сохраняются, автоматического расширения доступа нет.
Повреждённый ToolResult доверенного порта остаётся terminal contract error.

Новые model corrections используют существующий max_repairs совместно
с gate repairs (не более двух в сумме); каждый новый запрос расходует
существующий max_calls и timeout. При max_repairs=0 коррекции нет.
Повторная генерация не отменяет budget/cancellation/context/output guards.
Часть бюджета может быть использована ещё до gate; лимиты не увеличены.

После первого успешного инструмента runtime задаёт следующий обязательный
публичный read_file и byte offset из фактического coverage. Для этого
используется named read_file, без сужения схемы старых сообщений истории.
Повтор другого завершённого файла не закрывает обязательный шаг и получает
bounded discovery_step_required feedback. Это чтение публичных prerequisites,
а не готовое решение: модель генерирует native вызов, ToolPort возвращает
реальные данные, скрытые expected не используются. Read-only режим получает
актуальный progress на каждом шаге, не инструкции полноценного редактора.

Исходники и документация читаются страницами до 7000 байт (предел B04),
dataset — по-прежнему до 1024 байт на запрос и 8192 суммарно. Полная
публичная schema помещается в одну страницу и существующий ToolResult budget.
Только для текущего обязательного файла отсутствующие optional offset/limit
заполняются из next_read и подтверждённого next_offset. Явные аргументы
модели не заменяются; неверный offset/path остаётся отказом. Возвращаемые
метаданные отмечают pagination_source=runtime_prerequisite, история native
вызова сохраняется, проверка доставки использует фактический offset.

## Безопасная диагностика A → B

ERROR содержит fixed message code и data.runtime:

```json
{"runtime":{"code":"unknown_tool","stage":"tool_validation","phase":"discovery","recoverable":true,"correction_attempt":1,"correction_limit":2,"model_attempts":3,"tool_name":null}}
```

Коды ограничены SAFE_CODES в runtime/recovery.py. Stages там же в STAGES;
phase — initialization/routing/discovery/planning/execution/finalization.
tool_name — один из пяти известных инструментов либо null. При terminal
ошибке может добавляться только allowlisted exception_type, без сообщения.
Нет raw model body, аргументов, содержимого файлов, task text, private
evaluation или секретов. AgentOutcome.error сохраняет исходный fixed code.
model_usage.ok по-прежнему отражает provider request; результат decoding
уточняется runtime diagnostic с stage=model_decode, а не выводится из ok.

B должен расширить ERROR validator и runtime_error allowlist. Текущий
controller теряет эти данные/отображает часть кодов в agent_failed. Запрос
передан в PR #24, комментарий 7433108204. Общие EventKind/types не меняются.
До B-update observer может сохранить очищенный A EventSink; нельзя обещать,
что эти поля уже сохраняются PostgreSQL/UI без совместной проверки B.

## Opt-in real discovery probe

```sh
python -m agent_core.agents.analyst.discovery_probe --confirm-freemium
```

Тот же production AgentRuntime/ModelGateway/AnalystWorkflow. Диагностический
subclass включает только research/plan и read-only schemas. Port читает
исключительно пять public файлов ads-analytics из allowlist; произвольных
host paths, записи и исполнения нет. Вызов gate считается ошибкой probe.

Максимум 16 последовательных model calls, 180 секунд, 2 corrections/repairs.
Необходимо successful list_files(src), полные README/schema/source/tests,
bounded input sample, доставка всех страниц в успешные модельные запросы
и implementation plan после исследования. Проверка учитывает UTF-8 coverage,
а не только события TOOL_FINISHED. Публикуется source SHA256.
Diagnostic AgentOutcome.succeeded=false, product_e2e=false; положительный
receipt и выполнение аналитики не имитируются.

Для настоящего E2E координатор пересобирает integration worker в VM из
нового A SHA и совместимого B SHA, проверяет исходники и один --real --once.
Необходимы реальный source diff, execution/tests, artifacts, независимые
primary/variant/empty, receipt/digest, execution_verified=1, fixture_mode=0,
коммит кандидата и публикация. Диагностический probe их не заменяет.


## A03-EXECUTION-FIX / COORD-10–11

После принятой изменённой реализации runtime сам запускает фиксированные публичные
команды профиля и полностью читает текстовые артефакты через прежний ToolPort.
Модель не выбирает argv/cwd. Нет subprocess/exec/import кандидата на host.
Syntax/source rejection и неуспешная public verification требуют новой правки
реализации. Каждая такая фаза расходует общий corrections + gate repairs <= 2.
Тот же ошибочный исходник и исходный baseline не отправляются повторно на исполнение.
Синтаксическая диагностика содержит разрешённый путь, номер строки, ограниченный
фрагмент публичного исходника и прочитанного публичного теста. Command diagnostics
используют только доступные B public metadata; A не восстанавливает скрытый traceback.
После отрицательного gate также требуется изменённый кандидат. Итоговая публикация
остаётся обязанностью B: положительный receipt не заменяет trusted finalization.

Расход COORD-11 Ultra: 143723 prompt против 4901 completion tokens. Последовательные
запросы повторно передают растущую историю, включая исходники и версии кандидата.
Устранены модельные запросы выбора команд/чтения артефактов, повторные подсказки
next_read и дублирующее описание команд в профиле. Native function pairs, state IDs,
полные материалы исследования и общие byte limits сохранены. Старые source bodies
не удаляются: без реального provider probe безопасность такого сокращения не доказана.
Экономия в реальных токенах пока не измерена; offline happy path: 9 вместо 13 запросов.
# FINAL-REPAIR-FIX public repair contract

After a public failure, the runtime supplies the latest complete inspected
source, bounded public README/test context, the fixed error code and any
allowlisted B fields (exit_code, exception_type, public source path/line).
Expected/actual values cross only in B's explicitly marked
`public_diagnostic={visibility:"public",test_path,test_name,expected,actual}`
where test_path and test_name match a fully inspected public test. Raw stderr,
hidden evaluator details and arbitrary tool text are never promoted to this
payload. Public artifact consistency uses the separate fixed code
`public_artifact_consistency_failed` and optional bounded
`public_mismatch={path,field,expected,actual}` from A's public artifact check.
This code and B's operator allowlist require joint confirmation.

`replace_source(path,old,new)` is a model-facing exact unique-span edit after
research and plan. The runtime validates the complete resulting Python file,
existing allowed path and source guards, and dispatches only `write_file`
through the existing ToolPort. It does not add a ToolPort capability or run
candidate Python on the host. Identical failed source, baseline reuse, partial
source and report substitution have distinct fixed codes.

The shared repair budget is `min(context.max_repairs,5)`, with normal default
2. Experimental 5 is opt-in by the trusted caller. `max_calls` and timeout
are unchanged. A passing independent gate still controls final acceptance.
# CONTEXT-AND-PATCH-FIX

When the next request approaches the existing 65536-byte context limit, the
runtime starts a fresh valid model history from trusted state: current profile,
original task, accepted plan, complete public read evidence (paths and hashes),
available current source, current phase, most recent relevant diagnostic,
prerequisite status and remaining model calls. Prior native pairs are removed
together; no orphan function response or stale functions_state_id is copied.
The trusted ReadTracker, tool results, budget, candidate and independent gate
state remain unchanged. If even the rebuilt request cannot fit, it fails closed.
The gateway measures encoded request bytes before every SDK call and emits
bounded category counts on overflow. This is context management, not proof of
candidate correctness.

Once public commands and required artifacts are verified for the current
source, the runtime invokes the independent gate without another model request.
The existing frozen receipt and no-post-pass-mutation rule remain. A negative
gate consumes the shared repair budget and returns only sanitized gate hints.

replace_source may include source_sha256. The runtime distinguishes zero,
multiple, stale revision and incompatible format; feedback gives a bounded
match count and latest source, with guarded full write_file as fallback.
Identical rejected patches are not retried indefinitely. B must approve any
new operator-visible diagnostic fields before storing them; raw HTTP bodies,
exception messages and credentials are never sent to the model.
