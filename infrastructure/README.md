# Локальная платформа B02

## Запуск

Нужны Git, Docker Engine 28+ с BuildKit или Docker Desktop с
Linux-контейнерами и Compose 2.30+. На Windows используйте WSL2 с
интеграцией Docker Desktop. Для первой сборки нужны доступ к Docker Hub,
GHCR, PyPI и npm, а также `openssl` для локальных паролей. Образы
фиксируют Python 3.11.18, Node.js 22.23.5, PostgreSQL 17.12 и Nginx 1.30.8.

Из корня репозитория подготовьте локальные файлы. Сохраните пароль B01,
если база уже была создана с ним.

```sh
cd infrastructure
(
  set -e
  umask 077
  if [ ! -e .env ]; then
    admin_password=$(openssl rand -hex 32)
    printf 'B01_POSTGRES_PASSWORD=%s\n' "$admin_password" > .env
  fi
  if ! grep -q '^B02_APP_PASSWORD=' .env; then
    app_password=$(openssl rand -hex 32)
    printf '\nB02_APP_PASSWORD=%s\n' "$app_password" >> .env
  fi
)
docker compose config --quiet
docker compose up -d --build --wait --wait-timeout 120
docker compose ps -a
```

- Frontend — <http://127.0.0.1:5173/>
- FastAPI — <http://127.0.0.1:8000/docs>
- Прямой healthcheck — <http://127.0.0.1:8000/health>
- Через Nginx — <http://127.0.0.1:5173/health>
- PostgreSQL доступен по `db:5432` внутри стандартной сети Compose.

`migrate` дожидается PostgreSQL и выполняет миграции один раз за запуск.
Перезапуск сохраняет данные и применённые миграции. Роль `mts_platform`
используется для инициализации PostgreSQL и миграций, а Backend подключается
как `mts_app` с другим Compose secret. `.env` исключён из Git.
Остановка через `docker compose down` сохраняет именованный том. Флаг
`--volumes` удаляет данные, поэтому используйте его только для
одноразового тестового проекта.

## Очередь в тестовом режиме

В обычном запуске каталог показывает только проекты с готовым baseline.
Спецификации C со статусом `design_only` недоступны для постановки задач.
Для проверки API и интерфейса включите синтетическую фикстуру.

```sh
B02_FIXTURE_MODE=1 docker compose up -d --wait --wait-timeout 120
curl -fsS http://127.0.0.1:5173/api/v1/projects
curl -fsS http://127.0.0.1:5173/api/v1/tasks -H 'Content-Type: application/json' \
  -d '{"title":"Проверить очередь","description":"Синтетическая задача","project_id":"b02-smoke"}'
docker compose exec -T backend .venv/bin/python -m worker --fake --once
```

Закладка Frontend показывает созданную задачу и события. Fake worker запускается
только с `B02_FIXTURE_MODE=1` и `--fake`, выполняет только `b02-smoke`
и завершает её контролируемым `failed`. Чтобы продолжать опрашивать очередь,
запустите worker без `--once`. Ctrl+C или SIGTERM завершат цикл.

Если нужен доверенный worker на хосте, явно добавьте `worker-host.yml`.
Он открывает порт базы только на loopback. Укажите ему файл с паролем
`mts_app`, который соответствует значению `B02_APP_PASSWORD` из `.env`.

```sh
B02_FIXTURE_MODE=1 docker compose -f compose.yml -f worker-host.yml up -d --wait
(
  set -e
  umask 077
  mkdir -p .local
  sed -n 's/^B02_APP_PASSWORD=//p' .env > .local/app-password
)
export POSTGRES_PASSWORD_FILE="$PWD/.local/app-password"
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=mts_app B02_FIXTURE_MODE=1
cd ..
PYTHONPATH="$PWD" uv run --directory backend --frozen python -m worker --fake
```

После работы с локальным worker остановите тот же стек из `infrastructure/`
командой `docker compose -f compose.yml -f worker-host.yml down`.
Чтобы вернуть обычный Backend без фикстуры, запустите основной Compose без
`B02_FIXTURE_MODE` после остановки тестового стека.

## Модульные тесты и команды для CI

Вне контейнеров нужны Python 3.11, uv 0.13.11+, Node.js 22.18+ в ветке
22 LTS и npm 10. Установка и проверки выполняются из корня репозитория.

```sh
uv sync --directory backend --frozen
npm --prefix frontend ci
python -m unittest discover -s tests -v
PYTHONPATH="$PWD" uv run --directory backend --frozen python -m unittest discover -s tests -v
npm --prefix frontend test
npm --prefix frontend run build
bash infrastructure/test-backend-postgres.sh
```

Последняя команда использует Docker, отдельный проект, одноразовый том
и loopback-порт 55432. Если он занят, задайте `B02_PG_HOST_PORT`.
Тесты на PostgreSQL выполняются с `B02_PG_INTEGRATION=1`, который
устанавливает скрипт. При обычном модульном прогоне они пропускаются.

Для локального Uvicorn задайте те же параметры подключения к базе, что
и для worker на хосте, и выполните
`PYTHONPATH="$PWD" uv run --directory backend --frozen uvicorn main:app`.
В другом терминале `npm --prefix frontend run dev` или, после сборки,
`npm --prefix frontend run preview`. Оба режима проксируют `/health`
и `/api/v1/` к FastAPI на loopback.

Описание схемы, интерфейса worker и вычисления digest — в
[backend/README.md](../backend/README.md).
