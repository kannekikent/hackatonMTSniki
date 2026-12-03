# Третья волна: совместимость и порядок интеграции

Срез COORD-05: 3 декабря 2026; main `86be01ce2cc0267eeb4cc588d2dc12747420bac8`. Contracts v1 сохранены. «Есть в main» ниже означает код компонента, а не состоявшийся E2E.

| Граница / владелец | Есть в main | Поставка третьей волны / зависимость | Приёмочная связь |
|---|---|---|---|
| A02 → A03, @lit-kostyan, [#19](https://github.com/kannekikent/hackatonMTSniki/issues/19) | `run_agent(RunContext,ToolPort,EventSink,GatePort)->AgentOutcome`, SDK gateway, bounded plan/tool/gate/repair loop | Analyst specialization, предметный plan/анализ/отчёт; реальные tools B03 и проект C02 | Самостоятельный analyst из описания Task, настоящий GigaChat, src diff, report, события и receipt; без правки candidate после gate |
| B02 → B03, @flidwsws, [#18](https://github.com/kannekikent/hackatonMTSniki/issues/18) | API/UI, PostgreSQL migrations, lease/atomic claim/events, canonical digest; production worker пока fake-only | Trusted process adapter A02, workspace/Git, 5 tools, cancellation/deadline/lease; Docker Sandbox | Недоверенный код только в Sandbox, реальные exit codes; нет доступа к host/Windows/LAN/secrets/socket; отрицательные escape-тесты |
| C02 → B03 registry, B + @duckl1ngg | Generator и materialize, runnable template, отдельный evaluator | `base_commit` materialization → `RunContext.base_commit_sha` и trusted registry `ready/base_commit_sha` после проверки B | C02 `status=runnable` не равен B02 `status=ready`: /projects должен включить только реально материализованный baseline, без fake fixture |
| ToolPort, B; потребитель A | v1 call(ToolCall)→ToolResult, cancelled()→bool; имена в CONTRACTS | search_docs/list_files/read_file/write_file/run_command(argv,cwd,timeout_s), argv без host shell | Allowed roots, immutable data/tests, no symlinks/traversal, ограничение вывода; ToolResult.ok не означает успех задачи |
| EventSink / очередь, B; события A | callable Event→None, B назначает seq/UTC | B03 адаптер должен сохранить fencing/cancel/lease при синхронном runtime; A02 вызовы порта сами не прерывают зависший host process | Один worker/один запрос GigaChat одновременно; uniq(run_id,seq); потеря lease не даёт finalization |
| C02 execution → grader, B + C | `grade(eval_task_id,candidate_dir,evaluation_dir)->{passed,checks,metrics}`; CLI `--task-id --candidate-dir --evaluation-dir`, exit 0/1 | B03 контролирует primary/variant/empty, stages inputs, собирает outputs/`execution.json`, runner=`b03-sandbox-v1` | Evaluator вне candidate, fixture mode выключен, execution_verified=1; LLM/report не источник эталонов |
| Две привязки snapshot, B + C | B02 canonical hash: 8-byte BE path/content lengths + bytes; C02 evidence: `c02-evidence-v1`, per-file SHA/modes, 4-byte path length | Рассчитать оба на одном frozen candidate, связать с одним run и версиями, тест изменения после receipt | Hash C02 не подставлять в GateReceipt B. Имена candidate_sha256 в разных форматах не делают алгоритмы одинаковыми. Контракты не менять |
| GatePort / финализация, B; outcome A | GatePort.check()→GateReceipt, AgentOutcome содержит receipt_id/report/role; B02 deliberately не публикует ready | Ранний минимум B05 в текущем scope Issue B03 #18: trusted mandatory gate, commit/artifacts/comment/atomic ready/review UI; не весь B05 | Проверить происхождение/полноту receipt, canonical digest, allowed diff, report/code changed, cancel; commit+comment+ready атомарно; human accept отдельно |
| C03 → следующие роли, @duckl1ngg, [#20](https://github.com/kannekikent/hackatonMTSniki/issues/20) | Analyst C02, остальные проекты ещё спецификации | 6–8 декабря: существующие ETL/ML baseline, locked CPU dependencies, time split, реальные baseline metrics; затем A04/A05 и C04 | C03 не блокирует первый Analyst и не заменяет срочную передачу C02 в B03. ETL/ML independent/final grader расширяется C04 |

## Порядок работы и merge

1. A01/A02/B01/B02/C01/C02 и COORD-02/03/04 уже в main. Каждый начинает третью волну от свежего main. Существующую ветку после чужого merge обновляет её владелец обычным merge main, без force push.
2. Сначала B и C фиксируют примеры materialization/registry/execution evidence с двумя digest и mandatory check policy. Это согласование существующих интерфейсов, не изменение contracts v1; expected_role/eval metadata не передаются модели.
3. B03 может отлаживать ports с test runner; A03 — с fake ports только offline. C сначала помогает передаче C02, затем C03. Ни один такой прогон не помечается E2E.
4. Координатор принимает B03 safety/workspace/adapter PR после отрицательных tests и девяти CI checks, затем A03 на обновлённой базе. Если B03 не содержит раннюю trusted-финализацию #18, она отдельный blocker до demo; не использовать временный LLM success вместо gate. Временная интеграционная копия допустима, код чужой ветки не публикуется координатором.
5. В том же окне C03 merge возможен независимо после готовности; он нужен для следующих ролей, а не для выдачи первого Analyst. Все merge выполняет координатор после независимого approve, согласованных контрактов и CI.

## Первый настоящий E2E — 5 декабря

Обязательны все звенья: браузер POST task → единственный worker/lease → самостоятельный Analyst/plan → настоящий SDK request/tool continuation → реальная правка src через tools → Docker execution → trusted C02 checks на новых контролируемых inputs → canonical digest/receipt → проверенный commit, diff, report, artifacts и автоматический comment → ready_for_review → решение человека. Сценарий и отрицательные условия — [DEMO_ACCEPTANCE.md](DEMO_ACCEPTANCE.md).

A02 live gateway smoke и module CI уже подтверждены. Сейчас не подтверждены этот полный путь, готовность Sandbox, runtime adapter B, готовый registry ads-analytics и trusted finalization. Наличие A02 repair loop не заменяет эти зависимости.

Условия demo-ready: reproducible чистый запуск на Legion, проход security boundary tests, один фактический local E2E без ручной правки candidate, работа отмены/провала, evidence bundle и резервная запись. Публикация через любой туннель — только после local acceptance и проверки auth/capacity; [LEGION_PREP.md](LEGION_PREP.md). До этого доступ localhost/консоль VM.

## Девять required checks: инструкция координатору

На 3 декабря API branch protection показывает только `contracts-and-scope` required (App ID 15368), strict=true. Все девять main checks на 86be01c completed/success, но остальные пока НЕ required. COORD-05 настройки не меняет.

В Settings → Branches → main → Edit → Require status checks to pass → Search for status checks выбрать GitHub Actions app и ровно:

```text
contracts-and-scope
agent_core
backend
backend-postgres
frontend
data_platform
benchmark
compose-smoke
secrets
```

Существующий `contracts-and-scope` сохранить, добавить остальные восемь. Не выбирать workflow display names, `b02 / ...`, `b02-c02 / ...` и временные compatibility jobs. Сохранить require up-to-date/strict, независимый approve, dismiss stale reviews, resolution conversations, enforce admins, запрет force push/удаления и Coordinator-only merge. После сохранения прочитать API required_status_checks.checks и убедиться в девяти именах/app_id=15368; не заменять весь protection объект неполным PATCH.

Проверять run.event=`pull_request`, head SHA текущего PR и фиксированный merge snapshot; `workflow_dispatch` PASS не удовлетворяет обязательной проверке PR. Если shared main изменился, обновить рабочую ветку до нового synchronize. При GHCR EOF/not found читать лог и повторять только failed job; при постоянном отказе остановиться с blocker, не менять digest вслепую. Исторический Windows-only дефект общих tests при Git Bash на другом диске записан в #17; Linux CI прошёл, COORD-05 CI не переписывает.
