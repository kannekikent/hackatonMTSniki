# Первый настоящий Data Analyst — 5 декабря 2026

Будущая проверка после зависимых PR, не отчёт о состоявшемся e2e. Фиксировать main/image/baseline SHA, seed, run_id, версии, очищенный журнал, code diff, report, checks, receipt и digest. Credentials только локально у оператора, не в CI/candidate/артефактах.

| Шаг | Ответственный | Зависимость | Критерий успеха |
|---|---|---|---|
| 1. Запуск платформы | B @flidwsws | B01, migrations B02 | Compose healthy, API/proxy health=200, PostgreSQL доступен, trusted worker запускается документированной командой |
| 2. Создать задачу через API или UI | B | B02, проект C02 | POST /api/v1/tasks →201, UUID, queued; allowed_paths/acceptance выбирает сервер |
| 3. Получить задачу worker | B | B02 | Один atomic claim/lease, второй worker не исполняет задачу, queued→routing, известен base_commit_sha |
| 4. Выбрать Data Analyst | A @lit-kostyan | A02, минимум A03 | Runtime сам выбирает analyst из описания; routed event; expected_role не передаётся в Task/prompt |
| 5. Подключить ads-analytics | B + C @duckl1ngg | C02 baseline, workspace B03 | Отдельный учебный Git repo и per-run candidate от immutable base; данные read-only, исходники платформы/grader/private data недоступны |
| 6. Вызвать настоящий GigaChat | A | A02, ADR-002, ключ/CA оператора | Реальные tool-call/continuation, один запрос одновременно, лимиты/TLS; sanitized usage, неизвестные tokens=null |
| 7. Изменить код разрешёнными tools | A + B | A03, ToolPort B03 | Plan/tool events, реальный diff в src/, отчёт только в разрешённых roots; forbidden paths/traversal отвергаются |
| 8. Запустить программу в Sandbox | B | Минимум B03 | Реальное выполнение в non-root Docker, no network/caps, read-only rootfs, no-new-privileges, CPU/RAM/PID/time bounds; нет ключей/socket/host access |
| 9. Независимо проверить результат | C + B | Минимальный grader C02, GatePort B | Trusted snapshot/digest, reference calculation вне candidate; good проходит, bad/empty checks/stale digest fail; candidate не исполняется на host |
| 10. Артефакты и отчёт | A + B | A03, минимум B05 | Code changed, report существует, свежий receipt связан с digest; trusted commit/diff/hashes и comment; validating→ready транзакционно, cancellation блокирует ready |
| 11. Передать результат пользователю | B; принимает координатор | Artifacts/review API B, UI если готов | Пользователь получает code/report/checks/comment, может accept/reject только из ready; baseline не меняется автоматически |

Шаги перечислены по проверяемым результатам: физическое создание workspace/base SHA необходимо до run_agent и окончательного RunContext, даже если проверка выбранной роли указана раньше подключения проекта.

Минимум для предзащиты: A03 — выбор Analyst, plan, разрешённые tools, реальное изменение анализа пропусков, отчёт и запрос gate. Из A06 потребуется совместимый вызов GatePort и receipt/outcome; полный repair-loop не объявлять готовым без отдельного теста. B03 — workspace от существующего baseline, все ToolPort операции включая cancelled/search_docs и настоящий Sandbox с негативными тестами границ. C02 — воспроизводимые данные, исходный Analyst проект и минимальный независимый grader, перенесённый с C04.

Из B05 заранее нужен минимум доверенной финализации: frozen candidate, mandatory checks, allowed paths, code/report, актуальный digest/receipt, отсутствие cancellation, commit/diff/artifact hashes, atomic comment+ready, артефакты и human review. Нельзя заменить это LLM success или mock. B04/B06 results UI можно завершить позже при доступной API-проверке; ETL/ML, private final и три демонстрационных сценария остаются в общем плане до защиты.

Негативный минимум: failed grader, missing report, no code diff, stale digest, forbidden edit, cancelled run не получают ready. Блокер любого обязательного шага фиксируется с владельцем и фактическим результатом; частичный сценарий не записывается как сквозной успех. Координатор принимает PR, но не реализует эти компоненты за A/B/C.
