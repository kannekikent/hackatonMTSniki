# Локальная платформа B01

Frontend показывает результат запроса к `GET /health` каждые пять секунд. FastAPI выполняет `SELECT 1` в PostgreSQL и возвращает `200 {"status":"ok"}` либо `503` с полями `code` и `message`. Код `database_unavailable` означает, что API отвечает, но проверка базы не прошла.

## Запуск через Docker Compose

Нужны Git, Docker Engine 28+ с BuildKit или Docker Desktop с Linux-контейнерами и `docker compose` 2.30+. На Windows команды ниже рассчитаны на WSL2 с включённой интеграцией Docker Desktop. Для первой сборки нужны доступ к Docker Hub, GHCR, PyPI и npm, а также `openssl` для генерации локального пароля. Python и Node.js устанавливаются внутри образов.

Выполните из корня репозитория.

```sh
docker version
docker compose version
cd infrastructure
(umask 077; if [ ! -e .env ]; then
  password=$(openssl rand -hex 32) &&
    printf 'B01_POSTGRES_PASSWORD=%s\n' "$password" > .env
fi)
docker compose config --quiet
docker compose up -d --build --wait --wait-timeout 120
docker compose ps
```

- Frontend — <http://127.0.0.1:5173/>
- Backend — <http://127.0.0.1:8000/health>, OpenAPI — <http://127.0.0.1:8000/docs>
- PostgreSQL доступен по `db:5432` внутри сети Compose.

Локальный `infrastructure/.env` исключён из Git. Compose передаёт пароль по файлу в `/run/secrets/postgres_password` только PostgreSQL и Backend. Сохраните тот же `.env` между запусками. PostgreSQL использует пароль из файла при первой инициализации тома. Для смены пароля существующей базы нужно отдельно обновить роль PostgreSQL и пересоздать контейнеры с новым Compose secret.

## Приёмочная проверка и остановка

Команды выполняются из `infrastructure/`. Сначала проверьте API напрямую и через Frontend.

```sh
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:5173/health
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U mts_platform -d mts_platform -c 'SELECT 1;'
```

Откройте Frontend. После `docker compose stop backend` страница должна показать «Сервер недоступен». Затем запустите `docker compose up -d --wait backend` и дождитесь сообщения «Сервер и PostgreSQL доступны» на той же странице. `docker compose stop db` приводит к `503` на `/health` и статусу «Сервер отвечает, PostgreSQL недоступен». Для восстановления выполните `docker compose up -d --wait`.

Для проверки тома на пустом демонстрационном окружении создайте запись и прочитайте её после полного пересоздания контейнеров.

```sh
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U mts_platform -d mts_platform \
  -c 'CREATE TABLE IF NOT EXISTS b01_smoke (id integer PRIMARY KEY); INSERT INTO b01_smoke VALUES (1) ON CONFLICT DO NOTHING;'
docker compose down
docker compose up -d --wait
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U mts_platform -d mts_platform \
  -c 'SELECT id FROM b01_smoke;'
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U mts_platform -d mts_platform \
  -c 'DROP TABLE b01_smoke;'
```

Остановка — `docker compose down`. Именованный том сохраняется. Если нужно полностью очистить демонстрационную базу, `docker compose down --volumes` удаляет все её данные. При сбое запуска проверьте `docker compose ps` и `docker compose logs backend db frontend`.

## Локальная разработка и тесты

Вне контейнеров нужны Python 3.11, uv 0.13.11+, Node.js 22.18+ в ветке 22 LTS, npm 10 и PostgreSQL 17 для запуска Backend. Зафиксированные версии контейнеров — Python 3.11.18, Node.js 22.23.5, PostgreSQL 17.12, nginx 1.30.8. Зависимости устанавливаются по `backend/uv.lock` и `frontend/package-lock.json`.

Выполните из корня репозитория.

```sh
uv sync --directory backend --frozen
npm --prefix frontend ci

uv run --directory backend --frozen python -m unittest discover -s tests -v
npm --prefix frontend test
npm --prefix frontend run build
python -m unittest discover -s tests -v
```

Для запуска без Compose подготовьте локальную БД `mts_platform` и роль `mts_platform` с паролем. Положите этот пароль в локальный файл с ограниченными правами, например `backend/.env.pgpass`. Backend читает путь к файлу из `POSTGRES_PASSWORD_FILE`. При необходимости задайте `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB` и `POSTGRES_USER`. Их значения по умолчанию — `127.0.0.1`, `5432`, `mts_platform`, `mts_platform`.

```sh
export POSTGRES_PASSWORD_FILE="$PWD/backend/.env.pgpass"
uv run --directory backend --frozen uvicorn main:app --host 127.0.0.1 --port 8000
```

Во втором терминале выполните `npm --prefix frontend run dev` либо, после сборки, `npm --prefix frontend run preview`. Оба режима слушают `127.0.0.1:5173` и проксируют `/health` к `127.0.0.1:8000`. Остановите оба процесса через Ctrl+C.

## Границы этапа и upstream

B01 содержит проверку готовности платформы. Таблицы задач, REST-маршруты `/api/v1`, worker, агентное ядро и интеграция GigaChat относятся к последующим этапам. Конфигурация предназначена для локального демо.

Для оценки изучен [FastAPI Full Stack Template, commit f8c6c147](https://github.com/fastapi/full-stack-fastapi-template/tree/f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd) с [лицензией MIT](https://github.com/fastapi/full-stack-fastapi-template/blob/f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd/LICENSE). Его Python 3.14 и Bun отличаются от утверждённого окружения Python 3.11 и Node.js 22. Шаблон также включает авторизацию, почту, Traefik и Adminer. Реализация B01 написана отдельно с локальными lockfiles.
