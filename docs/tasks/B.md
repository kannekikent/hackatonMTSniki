# Разработчик B — Full Stack & Infrastructure (Codex)

План — 14 календарных дней, с 1 по 14 декабря 2026 года; оценки часов ориентировочные и проверяются по фактическим лимитам. Владелец только координирует и принимает результаты. A — `lit-kostyan`, Agent Core / Codex; B — `flidwsws`, Full Stack & Infrastructure / Codex; C — `duckl1ngg`, Data Science & Benchmark / Codex. Задачи выполняются после INIT-01; свою ветку создаёт назначенный разработчик.
Зоны: `backend/`, `frontend/`, `infrastructure/`. 50–65 активных часов. Использовать FastAPI Full Stack Template только после smoke; импортировать в свои зоны, не в корень. Если шаблон тяжёлый, минимальный FastAPI + React/Vite + PostgreSQL на тех же контрактах. B владеет DB, ports и sandbox, но не LLM и не grader. Один Issue — один PR.

## B01 — платформа (дни 1–2, 6 ч)
Зависимости bootstrap. Проверить upstream template, лицензию, commit, Docker/Node/Python совместимость; запустить образец. Подготовить `backend/`, `frontend/`, `infrastructure/compose.yml` и документацию локального запуска внутри зоны. Не копировать чужие root lockfiles, CI или AGENTS поверх комплекта. Отдельные lockfiles. Убрать лишнюю публичную авторизацию/email для local demo, если допустимо. Приёмка: API /health, frontend, PostgreSQL, clean start, всё bind localhost; понятный запуск на другом ПК. Если Docker/шаблон не запускается — отчёт и предложение минимальной альтернативы.

## B02 — DB, API, worker skeleton (дни 3–4, 8 ч)
Зависимости B01. Реализовать таблицы tasks, runs (UUID, lease, base_commit_sha, role, candidate/result), events (unique run_id/seq), artifacts, comments, migrations. REST API согласно docs/CONTRACTS.md, статусные переходы, worker с атомарным claim, единственный активный worker; in-process mock runner для тестов, explicit fake mode, не demo success. Entry `agent_core.entrypoint.run_agent` используется лениво после интеграции. B определяет канонический digest: SHA256 последовательности sorted UTF8 relative POSIX path + length-prefix path + length-prefix content (8-byte big endian), regular files only, исключить только .git metadata, caches вне candidate. Тесты: atomic claim, transition, event seq, stale lease, cancellation, no false ready. Приёмка: migrations clean DB, OpenAPI/fixtures, contracts tests.

## B03 — workspace/Git и базовый sandbox (дни 4–5, 9 ч)
Зависимости B02+C02. Учебный Git repo отделён от platform repo; копия baseline per run, отдельная ветка run/<uuid>, исходные данные read-only. Реализовать ToolPort, read/list/write, run_command argv, search_docs (минимальный поиск по Markdown), cancelled. Sandbox: non-root, read-only rootfs, no network/caps, no-new-privileges, resource limits, timeouts, separate mount, no secrets or Docker socket. Trusted controller на хосте, не вызывать shell из строки. Path traversal, symlinks, запрещённые файлы и root permissions тестировать. Приёмка: реальный файл меняется в candidate, не в baseline, тесты исполняются в sandbox; попытки escape/host access fail. Совместный e2e A03.

## B04 — интерфейс и таск-трекер (дни 6–8, 9 ч)
Зависимости B02; можно начать с API fixtures. UI: список задач, создание из проекта, очередь/статус, карточка run и агент, polling events, лог ошибок, loading/empty states, cancellation. REST only, типизированный API. Приёмка: create→queued→events, ошибка сети, отмена, отображение трёх ролей без ложной симуляции. Моки только в dev tests.

## B05 — gate, финализация и артефакты (дни 7–9, 10 ч)
Зависимости B03+C04. B вызывает trusted grader C отдельно от candidate и модели; snapshot digest, mandatory checks, проверка allowed paths, report, code changed, no cancellation, receipt binding. Не исполнять candidate на host. При успехе trusted commit, diff, report, artifact hashes, автоматический comment и status ready_for_review в транзакции. При failure — failed, ошибки; восстановление orphan commit/lease. Review accept/reject отдельно, baseline не меняется. Приёмка: missing report, stale digest, modified forbidden file, failed tests, empty checks, duplicate finalization, cancelled, bad artifact ID rejected. API artifacts и review.

## B06 — UI results и сквозной запуск (день 9, 6 ч)
Зависимости B04/B05/A06. Timeline, safe Markdown report, metrics, diff, commit, human review. Документировать запуск compose + trusted host worker, env, reset seed. Не передавать .env контейнеру с candidate. Приёмка: три реальных e2e сценария, пользователь видит code/report/comment, все компоненты запускаются на чистом ПК; CI module tests и общий контракт.

## B07 — dev benchmark support (дни 10–11 до freeze, 4 ч)
Устранить баги очереди/артефактов, добавить экспорт raw runs для C, измерить время, повторяемость. Приёмка: чистый reset, idempotent retry, crash recovery проверены; отчёт о версиях.

## B08 — UX, стабилизация и защита (дни 10–14, 4–13 ч)
Провести user testing совместно C, задокументировать реальные отзывы и fixes. Приёмка: финальный запуск без настроек вручную кроме локальных credentials; screenshots, demo instructions, offline backup recording честно помечена. Не менять API после freeze без согласования.

## Первый запрос для Codex
Прочитай README.md, AGENTS.md, CONTRIBUTING.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md, docs/SOURCES.md, docs/tasks/B.md. Выполни только B01 в b/B01-platform. Изменяй только backend/, frontend/, infrastructure/. Исследуй и запусти FastAPI Full Stack Template, зафиксируй upstream commit, лицензию и версии, адаптируй минимальный шаблон не перезаписывая общие файлы. Реальный /health, UI и PostgreSQL локально; никаких секретов, Docker socket в API/UI или заглушек выданных за рабочий продукт. Если не удаётся запустить, сообщи фактическую причину и минимальную альтернативу. Запусти доступные тесты, scope check. Отчёт и PR, без самостоятельного merge.

## Интеграционное уточнение COORD-02
Первый настоящий Analyst к предзащите 5 декабря требует A02/B02/C02 + минимум A03/B03 и trusted gate/finalization B05 (включая receipt/digest, code/report/commit/artifacts/comment и human review). Минимальный независимый Analyst grader поставляет C02 раньше C04. Runtime — официальный SDK, собственный ограниченный последовательный цикл, один поток по ADR-002; LangChain/LangGraph/OpenHands пока не используются. Это подготовка частей существующих задач, без изменения contracts v1. См. docs/INTEGRATION_CHECKLIST.md.
