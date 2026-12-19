# Быстрый старт

Это локальный запуск checkout из `main`. На Windows используйте WSL2 и Docker Desktop с интеграцией Linux containers. Подробные сценарии компонентов описаны в [infrastructure/README.md](../infrastructure/README.md) и [agent_core/README.md](../agent_core/README.md).

## Требования

- Git.
- Docker Engine 28+ с BuildKit или Docker Desktop с Linux containers.
- Docker Compose 2.30+.
- `openssl` для создания локальных паролей.
- Для доверенного real worker: Python 3.11, `uv` 0.13.11+ и доступный разрешённый GigaChat model ID.
- Сеть для первой сборки: образы Docker Hub/GHCR, Python зависимости PyPI и npm пакеты.

Образы Compose закрепляют Python 3.11.18, Node.js 22.23.5, PostgreSQL 17.12 и Nginx 1.30.8. Зависимости Python и frontend закреплены lock-файлами.

## Получить и запустить платформу

```sh
git clone https://github.com/kannekikent/hackatonMTSniki.git
cd hackatonMTSniki/infrastructure
```

Создайте локальные секреты в `infrastructure/.env` с правами только для владельца. Сохраните исходный пароль, если этот volume PostgreSQL уже создан:

```sh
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

Откройте интерфейс на <http://127.0.0.1:5173/>. API и health check доступны на <http://127.0.0.1:8000/docs> и <http://127.0.0.1:5173/health>. По умолчанию каталог показывает только проекты с готовым baseline.

## Просмотр интерфейса без провайдера

Fixture режим предназначен для проверки интерфейса и очереди. Он использует синтетическую задачу и fake worker, который завершает её контролируемым `failed`; это не запуск агента и не демонстрация успешного результата.

```sh
B02_FIXTURE_MODE=1 docker compose up -d --wait --wait-timeout 120
curl -fsS http://127.0.0.1:5173/api/v1/projects
curl -fsS http://127.0.0.1:5173/api/v1/tasks \
  -H 'Content-Type: application/json' \
  -d '{"title":"Проверить очередь","description":"Синтетическая задача","project_id":"b02-smoke"}'
docker compose exec -T backend .venv/bin/python -m worker --fake --once
```

## Запуск реальной задачи

Реальный worker запускается на доверенной машине отдельно от API и UI. На этой машине нужен Docker context с локальным Unix socket и Python 3.11/`uv`. Точные инструкции настройки Compose worker, baseline и локального пароля приведены в разделе B03 файла [infrastructure/README.md](../infrastructure/README.md).

1. Запустите Compose вместе с `worker-host.yml` и подготовьте доверенный каталог состояния по разделу B03.
2. Установите credentials и ID модели, разрешённые для вашего доступа и условий хакатона, в доверенное окружение worker. В `main` поддерживается официальный GigaChat SDK; Gemini относится к интеграции в открытых PR и не является провайдером опубликованного `main`.
3. Проверьте конфигурацию sandbox probe и доступность модели локально по инструкциям соответствующих модулей. Не передавайте ключи API в контейнеры кандидата, API или браузер.
4. Зарегистрируйте проект, запустите доверенный worker с `--real` и создайте задачу в интерфейсе. В каталоге выберите «Аналитика рекламных событий», затем проект `dev-analytics-001`; например, запросите подсчёт показов, уникальных кликов за 24 часа, CTR и пропусков категории по кампаниям.
5. После завершения просмотрите журнал, diff, отчёт, FinalGate и артефакты. `ready_for_review` требует независимого допуска; решение принять результат остаётся у пользователя.

Ключ, модель и отдельные параметры gateway задаются переменными `GIGACHAT_CREDENTIALS`, `GIGACHAT_MODEL` или ролевыми `GIGACHAT_MODEL_ANALYST`, `GIGACHAT_MODEL_ENGINEER`, `GIGACHAT_MODEL_ML`, а при необходимости `GIGACHAT_CA_BUNDLE_FILE`, `GIGACHAT_TIMEOUT_SECONDS`, `GIGACHAT_MAX_RETRIES`, `GIGACHAT_MAX_TOKENS`. Значения зависят от доступа провайдера; автоматический тариф или универсально бесплатный доступ не предполагаются. См. [agent_core/README.md](../agent_core/README.md).

## Replay

Replay — ускоренное (×10) воспроизведение сохранённых событий B24, а не новый вызов модели. В материалах сессии указаны online просмотр опубликованных артефактов и автономный HTML с журналом/списком артефактов. Эти артефакты и HTML не входят в опубликованный `main` и не приложены к репозиторию, поэтому запустить такой replay из чистого clone нельзя. Если координатор передаст автономный replay, укажите, что это сохранённый запуск, и не трактуйте его как live generation.

## Остановка и диагностика

Остановите real worker через Ctrl+C, чтобы он прервал работу и очистил запущенные им Sandbox контейнеры. Затем из `infrastructure/`:

```sh
docker compose -f compose.yml -f worker-host.yml down
```

Обычный Compose без доверенного worker:

```sh
docker compose down
```

Именованный volume PostgreSQL сохраняется. `docker compose down --volumes` удаляет локальные данные. Для диагностики проверьте `docker compose ps -a`, `docker compose logs backend db frontend`, health endpoint и настройки подключения; при ошибке credentials проверьте точный model ID, scope/доступ, сертификат и timeout в окружении доверенного процесса. Не включайте секреты и тела ответов API в публичные логи. Для незавершённых leases, Sandbox и C06 evidence используйте соответствующие разделы инфраструктурной инструкции.

Наличие локальной установки не гарантирует, что частный демонстрационный стенд принимает новые задачи или что провайдер доступен из любой сети.
