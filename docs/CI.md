# CI COORD-02

CI запускается на pull_request и push main, Python 3.11 / Node.js 22, permissions contents:read; credentials checkout не сохраняются. Секреты GigaChat не передаются. pull_request_target не используется, protection/rulesets не меняются. contracts-and-scope сохраняет job ID и обязательное имя; отдельные jobs расширяют покрытие, но не становятся required автоматически.

| Job | Установка / фактическая команда |
|---|---|
| contracts-and-scope | python scripts/ci_unittest.py tests, прежние author/branch и scope checks |
| agent_core | pip install -r agent_core/spikes/requirements-a01.lock; pip check; offline discovery agent_core/tests, SDK обязателен |
| backend | uv==0.13.11; uv sync --directory backend --frozen --python 3.11; uv run --directory backend --frozen python ../scripts/ci_unittest.py tests |
| data_platform | dependencies.lock.json требует пустой third_party_dependencies (C01 stdlib); offline discovery data_platform/tests; python -m data_platform.fixture --check |
| benchmark | тот же C01 lock; offline discovery benchmark/tests (спецификации, не реальный benchmark) |
| frontend | Node 22 + npm 10; npm ci --engine-strict из package-lock; node --test frontend/tests/*.test.mjs; npm --prefix frontend run build |
| compose-smoke | disposable project coord02-ci, случайный masked DB password без repository secrets; config --quiet, up --build --wait; реальный health API/proxy/UI и SELECT 1; always down --volumes |
| secrets | официальный Gitleaks 8.30.1, checksum архива; pinned upstream config без PR allowlists; range merge-base(base,head)..head, push from zero — вся история head |

ci_unittest.py отклоняет missing directory/import, нулевой suite и любой skip. Блокирует внешние socket connect/connect_ex во время discovery/tests; loopback/Unix sockets разрешены для внутренних механизмов asyncio. Удаляет GIGACHAT_* из среды тестового процесса. Это offline unit runner, не изоляция недоверенного кода. Настоящий provider smoke и candidate execution не запускаются в CI. Если C добавит зависимости, lock declaration check намеренно упадёт до настройки locked install, а не молча пропустит пакеты.

Проверка секретов: [официальный CLI](https://github.com/gitleaks/gitleaks), [версия 8.30.1](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1). Полная redaction, без публичного отчёта с найденными значениями, ignore inline allow и .gitleaksignore. .env/.env.*, private keys и сертификаты исключены из Git (шаблон .env.example разрешён), local venv/cache/node_modules/dist/generated artifacts уже игнорируются. Это защита от случайного добавления, не исключения сканера: tracked .env, сертификаты, fixtures, lockfiles и generated файлы сканируются как остальные diff. Широкого allowlist нет. Gitleaks не доказывает отсутствие всех возможных видов секретов.

Локально использовать те же команды из корня (backend runner — из backend через uv). На Windows Python 3.11 запускать с -X utf8 или PYTHONUTF8=1. .gitattributes фиксирует LF для byte-hashed fixtures. benchmark C01 использует str(Path) при сравнении с POSIX template_spec: на Windows validate_catalog даёт wrong template; это вопрос C, не исправление COORD-02. Linux CI проверяет целевую среду. Недоступный локальный Docker daemon не считается успешным smoke; результат GitHub-hosted job фиксируется отдельно.

[uv frozen installation](https://docs.astral.sh/uv/guides/integration/github/) сохраняет существующий backend lockfile. Ошибки установки/конфигурации не подавляются; continue-on-error и условного пропуска тестов при отсутствии зависимостей нет.
