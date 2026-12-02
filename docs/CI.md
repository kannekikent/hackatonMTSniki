# CI COORD-03

Все PR и push main запускают проверки без path filters. Изменение contracts запускает все компоненты. COORD-04: все jobs явно checkout неизменяемый github.sha события (PR merge commit, не head). CI_BASE_SHA зафиксирован из event payload и обязан быть предком source. Движущийся origin/main больше не подмешивается независимо в каждом job. Strict branch protection требует нового события/проверок при изменении main.

Для compatibility объединяются только фиксированные INTEGRATION_REF/ADDITIONAL_REF SHA. Source timestamp задаёт AUTHOR/COMMITTER_DATE, author/committer/message фиксированы; поэтому все jobs одного target получают один и тот же commit/tree. Регрессионный test_snapshot_is_reproducible_across_jobs проверяет повторяемость. В логах source/base/snapshot SHA и tree. Ничего из синтетических commits не push. Scope и Gitleaks проверяют исходный PR diff.

## Jobs и test discovery

| Стабильный check context | Проверка |
|---|---|
| contracts-and-scope | Общие unittest tests/, author/branch и scope |
| agent_core | Module-owned lock, все тесты agent_core/tests, SDK обязателен |
| backend | Module-owned uv.lock; backend/tests кроме test_postgres*.py |
| backend-postgres | Все test_postgres*.py на настоящем disposable PostgreSQL + общие контракты; отказ при недоступной БД |
| frontend | Recursive *.test.mjs/js/ts в frontend/tests; TypeScript/Vite production build; negative build fixture |
| data_platform | Все data_platform/tests и fixture --check |
| benchmark | Все benchmark/tests, формат/спецификации; не настоящий agent benchmark |
| compose-smoke | Clean Docker build, up --wait, HTTP/DB, B02 migration/app secret checks; negative Docker/migration/health fixtures |
| secrets | Gitleaks git range + synthetic rejection/redaction probe |

Точные фактические имена подтверждаются API check-runs в COORD-03-report.txt. Job IDs python-components с matrix name совпадают с context соответствующего компонента. Пока main содержит B01, backend-postgres явно сообщает NOT APPLICABLE: suite отсутствует. Это не пропуск существующих тестов: при наличии B02 migrate.py отсутствие PostgreSQL suite всегда ошибка, независимо от compatibility input. В B02 compatibility отсутствие suite также ошибка. Каждый настоящий PostgreSQL прогон требует минимум 10 тестов (--min-tests 10), без skip; усечение набора ниже принятого B02 не даёт ложный PASS. Ни один skip не разрешён.

Новые unit tests добавляются в согласованные tests/ как test*.py и обнаруживаются автоматически. Backend integration tests имеют префикс test_postgres*.py; новые файлы с этим префиксом автоматически попадают в PostgreSQL job и исключаются из unit job. Не добавлять DB skip в unit-файл: strict runner отклонит его. PostgreSQL набор opt-in включается B02_PG_INTEGRATION=1 только после реальной готовности отдельной БД. Frontend discovery рекурсивный. TAP требует единственный TAP version 13 и ровно по одному tests/pass/fail/cancelled/skipped/todo summary, tests>0, pass=tests, остальные=0; not ok/Bail out/неполные или дублированные итоги отвергаются даже при exit=0. Python runner также отклоняет missing directory/import, empty suite, unexpected skip и failed/error tests.

## Locks и зависимости

Python 3.11, Node.js 22/npm 10; Actions закреплены на SHA официальных репозиториев, uv==0.13.11. Существующий A01 использует requirements-a01.lock; C01 явно declares stdlib-only в data_platform/dependencies.lock.json. Предпочтительный механизм следующих этапов: разработчик добавляет в своей зоне pyproject.toml + uv.lock и обновляет lock. scripts/ci_install_python.py автоматически использует эту пару с uv sync --frozen; неполная пара или незадекларированные C-зависимости — блокирующая ошибка. Модуль с uv.lock тестируется через uv run --directory MODULE --frozen. Не перечислять вручную новые пакеты в YAML, не заменять locked install обычным разрешением зависимостей. Frontend использует npm ci --engine-strict/package-lock.json. При добавлении shared dependencies согласовать их владельца; не копировать чужие lockfiles.

## PostgreSQL и Compose

scripts/ci_postgres.sh адаптирует существующий infrastructure/test-backend-postgres.sh: отдельный Compose project и пустой volume, db + worker-host.yml только для loopback-подключения тестов, strict PostgreSQL suite вместо permissive unittest discovery. Генерируются B01_POSTGRES_PASSWORD (admin mts_platform) и B02_APP_PASSWORD (mts_app), masked в Actions; файлы admin/app создаются umask 077 вне repo. B02_TEST_ADMIN_FILE/B02_TEST_APP_FILE указывают туда, B02_TEST_PORT=55432, PYTHONPATH=root. Интеграционный setUpClass сам применяет миграции к чистой БД; проверяются повторные миграции, app rights, atomic claim/singleton, leases/cancellation/events/artifacts. После положительного набора та же команда обязана упасть с остановленной PostgreSQL. SQLite/PGlite/mock не используются.

scripts/ci_compose.sh генерирует те же два независимых пароля в памяти процесса, не записывает их в Git/артефакты. B01_POSTGRES_PASSWORD монтируется только db/migrate; B02_APP_PASSWORD — migrate/backend. При B02 smoke подтверждает exited=0 migrate, healthy db/backend/frontend, 200 /health напрямую и через Nginx, frontend HTML, /api/v1/projects ровно по ready manifests (при C01 ожидается пустой список), mts_app SQL connection и NOSUPERUSER, отсутствие admin-secret mount/file в backend, импорт contracts в контейнере и отсутствие опубликованного db port в платформенном Compose. B02_FIXTURE_MODE не включён; b02-smoke или ads-analytics не требуют до принятия C02. Это platform smoke, не Sandbox и не agent e2e.

Cleanup trap всегда выполняет down --volumes --remove-orphans с сохранением исходного failure; ошибка cleanup тоже ошибочна. При провале до cleanup выводятся ps и ограниченные logs через redactor, заменяющий текущие credential/password/token значения. Полные env/config/inspect не печатаются, секреты и raw artifacts не загружаются. Полная redaction произвольно преобразованных строк не гарантирована — разработчики также обязаны не логировать секреты (migrate B02 уже очищает ошибки).

## Offline и безопасность

permissions contents:read; repository default проверяется отдельно, workflow его сужает. persist-credentials=false, pull_request_target и реальные GigaChat запросы/секреты отсутствуют. Пользовательские строки передаются в env/argv с quoting; branch/title не исполняются как shell source. Timeouts 10–25 min, concurrency отменяет устаревшие runs, inputs.integration_ref выделяет compatibility run в отдельную группу. Пакеты устанавливаются до offline suite из lockfiles.

Socket monkeypatch — дополнительный guard Python TCP connect, не полноценная сетевая изоляция. Loopback/Unix допускаются для asyncio/PostgreSQL. Subprocess/native extension (включая libpq), DNS и намеренный обход monkeypatch им не изолируются. В runner не передаются GIGACHAT_*; непривилегированные контейнеры platform tests не означают готовый candidate Sandbox. Агентно-сгенерированный код на доверенном хосте CI не исполняется.

Gitleaks 8.30.1 официальный архив закреплён SHA256; config extends встроенные правила, без PR allowlists/inline allow/.gitleaksignore. --redact=100, без raw report. Range merge-base(base,head)..head, при нулевом before — вся head history. Gitignore не исключает tracked файлы из git scan; .env.example не является scanner allowlist. .gitattributes фиксирует LF fixtures. Отсутствие срабатывания не доказывает отсутствие любого секрета.

## Воспроизведение

Из root: python scripts/ci_unittest.py tests; python scripts/ci_install_python.py MODULE; python scripts/ci_run_component.py MODULE. Для Python modules с uv нужен uv==0.13.11. Node: npm --prefix frontend ci --engine-strict; python scripts/ci_frontend.py; npm --prefix frontend run build. На Linux с Docker: bash scripts/ci_postgres.sh и bash scripts/ci_compose.sh. Они удаляют только свои disposable CI projects/volumes. На Windows Python 3.11 запускать с PYTHONUTF8=1; Linux/Docker проверки предпочтительнее. Известная Windows POSIX-path ошибка benchmark C01 не исправляется координатором.

Негативные fixtures встроены в общие tests/ и CI scripts: failed/missing-dependency/empty/skipped unit suite, foreign scope change, HTTP 503; frontend invalid source в temp copy; Docker invalid build context, actual migrate с отсутствующим APP_PASSWORD_FILE, unhealthy backend override вне репо; real PG unavailable; synthetic token вне истории проекта. Успех сломанной операции — ошибка probe. Теперь обязательны точный ожидаемый exit и diagnostic marker: timeout/missing executable/несвязанный отказ больше не считаются успехом negative probe. PostgreSQL требует connection refused; migrate — Migration failed (RuntimeError); health — unhealthy; Docker build — nonexistent-command. Frontend сначала собирает clean temp copy, затем требует exit=2 и TS1109; synthetic secret требует actual github-pat/.env finding в временном redacted JSON, который удаляется и не загружается.

## Проверка B02 без публикации чужого кода

PR #13/#14 при начале COORD-03 не объединены; перед COORD-04 #16 уже MERGED (4360230), а #13 ещё открыт. COORD-03 включает необходимый координаторский CI из #13; не утверждает его merge. Временный B02 compatibility workflow только для coord/COORD-02-integration (PR #13) вызывает тот же reusable integration.yml с immutable B02 fc92833d513b3baab93da311d40a3e1c3cbc102c. Каждый job локально объединяет фиксированный event merge snapshot + этот B02 SHA; синтетические коммиты не push. Имена b02 / ... временные, их НЕ делать required. Код/PR/ветки разработчика не меняются. Ссылки и результаты в отчёте; ни одна проверка main-only не выдаётся за B02.

## Настройка branch protection после принятия

Ничего не менять автоматически. Координатор в Settings → Branches → main → Required status checks сохраняет contracts-and-scope (GitHub Actions app), strict/up-to-date branch, один независимый approve, dismiss stale approvals, resolution conversations, запрет force push/удаления и enforce admins. После подтверждения всех stable contexts на обычном PR добавить: agent_core, backend, backend-postgres, frontend, data_platform, benchmark, compose-smoke, secrets. Использовать фактические имена check-runs из отчёта, не workflow display names и не b02 / ... . Сохранить Coordinator-only merge Ruleset active с единственным Repository Admin bypass только via PR; не включать bypass для произвольных разработчиков. Требуемые checks не заменяют независимое review YAML/скриптов, изменяемых самим PR.

Источники: [GitHub secure use](https://docs.github.com/en/actions/reference/security/secure-use), [pull_request merge ref](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request), [Gitleaks 8.30.1](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1).

## COORD-04: порядок слияния и текущая проверка

В #13 обновлена существующая ветка обычным merge main без force push. Все конфликтные CI-файлы сначала взяты из принятого COORD-03 main; затем внесены только описанные точечные исправления. Архитектурные документы, ADR-002, ROADMAP и task docs COORD-02 сохранены. Старые scripts не восстановлены. GitHub PR merge не выполняется агентом, protection/rulesets не меняются.

Временный compatibility workflow теперь привязан к PR number=13. Target b02 использует fc92833d513b3baab93da311d40a3e1c3cbc102c; дополнительный b02-c02 — тот же B02 + C02 0bdc994056b696d47ebb50094bb03f2fec553779. Это независимые immutable snapshots. b02 / ... и b02-c02 / ... не делать required на обычных PR. Наличие successful B02 не означает успешный C02: фактические результаты каждого target и ограничения фиксируются отдельно в COORD-04-report.txt.

Резервный ручной запуск COORD-04: workflow_dispatch этих же workflows требует immutable base_sha; source остаётся github.sha события dispatch. Contracts dispatch выполняет author/branch/scope с github.actor/ref_name и base_sha, а не пропускает их. Для PR #13 ручной B02 compatibility запускает оба фиксированных target. API не позволяет трактовать старые PASS как проверку нового SHA.

