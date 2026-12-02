# COORD-02 — совместимость, срез main 8d9a921

Канон — contracts/types.py и docs/CONTRACTS.md, v1 без изменений. Аудит статический: рабочие runtime/worker/ports/grader отсутствуют; совместимость будущих реализаций нельзя доказать e2e.

| Граница | Наблюдение | Действие / вопрос владельцу |
|---|---|---|
| RunContext | run_id, Task, base_commit_sha, max_calls=30, timeout_s=1200, max_repairs=2; expected_role отсутствует | A02/B02: передавать этот объект, база до runner; где фиксируется immutable base учебного repo? |
| ToolPort | call(ToolCall)→ToolResult, cancelled()→bool; локальная count_missing spike не реализация порта | B03/A02: whitelist/args по CONTRACTS; ToolResult.ok не означает готовность задачи; не подключать spike как production runner |
| EventSink | callable Event→None, без seq/at в Event | B02 назначает seq/UTC при сохранении; A не пишет DB/status. Проверить unique(run_id,seq) и порядок после retry |
| GatePort | check()→GateReceipt, без candidate аргумента | B привязывает порт к workspace/snapshot. C grader возвращает dict, не GateReceipt; B адаптирует и проверяет происхождение |
| AgentOutcome | succeeded, role, receipt_id, report_path, numeric metrics, error; commit_sha не входит | A03 возвращает outcome, B финализирует commit отдельно; succeeded не разрешает ready без trusted checks |
| Candidate digest | Docs: sorted POSIX paths+bytes; B02 уточняет length prefixes 8-byte big endian. Реализации ещё нет | B02: один алгоритм/тест-вектор, UTF8 byte sort, length в байтах; B/C проверить один frozen snapshot, удаления, symlinks/special files, excludes только .git, caches снаружи |
| Переходы | queued→routing→running↔validating→ready→accepted/rejected; active→failed/cancelled, terminals immutable | B02/B05 валидируют до записи; ready_preconditions только необходимые условия, не полная проверка mandatory checks/артефактов/trusted receipt |
| Grader | validate_grade_result согласован с JSON v1; grader.py отсутствует, C01 design_only | C02/B: passed/checks/metrics, непустые mandatory checks, unique names, finite numeric metrics; eval ID отдельно от runtime UUID |

Вопросы до подключения A/B/C:

1. B+C: согласовать CLI exit codes. Предложение для обсуждения: JSON валидного grading result на stdout; distinct execution/config error, не путать с checks failed. До согласования код не меняется. stderr очищен, без секретов в feedback.
2. B+C: кто запускает candidate в Sandbox, передаёт ограниченные outputs grader и подтверждает immutable digest? Не import/exec candidate на host. Нужен тест подмены outputs/файлов после receipt, не только schema validation.
3. B: mandatory check names/policy хранить доверенно: GateReceipt.passed проверяет непустую конъюнкцию, не полноту списка. ready_preconditions не доказывает allowed_paths, роль маршрутизатора и подлинность receipt. Это обязанности B gate, не повод менять v1.
4. A+B: роли и RunContext не содержат model id/per-call timeout; настройки остаются конфигурацией gateway. Usage/token неизвестность=null должна жить в event/artifact payload, не numeric-only AgentOutcome.metrics / grader metrics.
5. C+B: benchmark/specs.py требует status=design_only и C01 baseline_stage; после C02 validator/каталог потребуют согласованного обновления внутри зоны C. Не удалять защиту до runnable baseline; generator/private answers не копировать в candidate.
6. Координатор: подтвердить правила бесплатного API/числа разных моделей; smoke этого не устанавливает. A01 Issue #1 ещё открыт; B01 PR описывает старый Docker blocker, более поздняя успешная приёмка дана заданием COORD-02 без публичного протокола.

Исправленные расхождения: ADR-002 pending и LangGraph-first заменены принятым SDK/runtime; PROJECT_STATE/README актуализированы; roadmap/tasks отражают ранний Analyst grader C02 и минимум B03/B05 к 5 декабря. Внутренние README C01 исторически описывают grader как C04; новая координаторская постановка C02 уточняет перенос, чужие каталоги COORD-02 не редактирует. Новых требований и изменений contracts v1 нет.

Обнаружено при локальном прогоне Python 3.11 на Windows: benchmark/specs.py сравнивает str(relative Path) с POSIX template_spec и выдаёт wrong template. Вопрос C: использовать POSIX представление в своей зоне отдельным PR. Чтение UTF8 требует -X utf8; byte-hashed fixtures требуют LF, закреплено общей .gitattributes. Backend и agent offline suite проверяются отдельно.
