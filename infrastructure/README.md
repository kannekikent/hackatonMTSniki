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

## B03 · ads-analytics

Для B03 нужны Linux-контейнеры, локальный Docker context с Unix-сокетом,
Git, Python 3.11 и uv. На macOS используйте Docker Desktop и включите в
нём доступ к каталогу, где будут находиться рабочие копии. Для запуска из
Windows используйте WSL2. Команды ниже выполняются из корня репозитория.
Сначала подготовьте `infrastructure/.env` по шагам выше.

```sh
docker compose --env-file infrastructure/.env -f infrastructure/compose.yml \
  -f infrastructure/worker-host.yml up -d --build --wait --wait-timeout 120
uv sync --directory backend --frozen
uv sync --directory agent_core --frozen

export B03_STATE="$(cd .. && pwd -P)/.mts-analytics-local"
mkdir -p -m 700 "$B03_STATE"
( umask 077; sed -n 's/^B02_APP_PASSWORD=//p' infrastructure/.env > "$B03_STATE/app-password" )
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=mts_app
export POSTGRES_PASSWORD_FILE="$B03_STATE/app-password"
export PYTHONPATH="$PWD"
uv run --directory backend --frozen python -m worker --register --state-dir "$B03_STATE"
docker pull python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1
curl -fsS http://127.0.0.1:5173/api/v1/projects
```

Команда регистрации материализует учебный Git-репозиторий и приватные данные
проверки C02 за пределами исходников платформы. По умолчанию используется
smoke-датасет. Для локального синтетического demo передайте `--dataset` с
абсолютным путём к валидному JSON C02. Меняйте датасет после завершения
предыдущих задач. Задачи с прежним base SHA получают ошибку
`baseline_unavailable` при смене зарегистрированного baseline.
Храните каталог состояния и именованный том PostgreSQL между запусками.

В той же оболочке настройте `GIGACHAT_CREDENTIALS` и `GIGACHAT_MODEL` по
[инструкции A02](../agent_core/README.md). При необходимости укажите
`GIGACHAT_CA_BUNDLE_FILE`. Используйте доверенный локальный источник
переменных с правами доступа владельца. Секреты получает только процесс
агента, которому нужен провайдер. Для штатного запуска выполните:

```sh
uv run --directory backend --frozen python -m worker --real --state-dir "$B03_STATE"
```

В [интерфейсе](http://127.0.0.1:5173/) выберите «Аналитика рекламных событий»
и создайте задачу для `dev-analytics-001` с описанием «Посчитай показы,
уникальные клики в течение 24 часов, CTR и пропуски категории по кампаниям».
Успешная независимая проверка открывает отчёт, изменения и кнопки решения.
Остановка worker через Ctrl+C прерывает работу, убирает запущенные им
sandbox-контейнеры и затем позволяет остановить Compose:

```sh
docker compose --env-file infrastructure/.env -f infrastructure/compose.yml \
  -f infrastructure/worker-host.yml down
```

Обычный Compose без `worker-host.yml` не публикует PostgreSQL. В режиме с
локальным worker порт PostgreSQL доступен только на loopback. У FastAPI и
Nginx отсутствует доступ к Docker-сокету. Не выставляйте этот локальный
интерфейс с правом review в общую сеть. Модельный процесс A02 содержит
доверенный код из checkout и работает на хосте. Сгенерированный Python
выполняется внутри ограниченных контейнеров. Настройки рассчитаны на
локальные учебные проекты с синтетическими данными.

Для повторного прогона проверок из корня:

```sh
python3.11 -m unittest discover -s tests -v
python3.11 scripts/ci_run_component.py backend
B02_PG_HOST_PORT=55433 bash infrastructure/test-backend-postgres.sh
npm --prefix frontend test
npm --prefix frontend run build
PYTHONPATH="$PWD:$PWD/backend" backend/.venv/bin/python infrastructure/probe-b03-sandbox.py
```

Пробы читают лимиты из cgroup v2 и запускают кратковременные контейнеры с
синтетическими файлами. Worker использует один активный lease. При жёсткой
остановке следующий запуск worker с тем же каталогом очищает оставшиеся
sandbox-ресурсы и закрывает задачу после истечения аренды.

## B04 · чтение и живой Analyst E2E

Обычный вызов ToolPort `read_file({"path":"src/analyze.py"})` сохраняется.
Новые необязательные аргументы `offset` и `limit` задают позицию в байтах
UTF-8 и максимальный размер фрагмента от 1 до 7000 байт. Ответ содержит
`offset`, `next_offset`, `total_bytes` и `truncated`. Последняя страница
имеет `next_offset=null`. Следующая страница начинается с `next_offset`.
Если размер не вмещает один символ, запросите больший фрагмент. Начало
внутри символа, защищённые пути и файлы со ссылками отклоняются.
Контроллер учитывает размер экранированного JSON. Общий бюджет контекста
и лимит ответа по-прежнему проверяет Agent Core. Прежний валидатор A03
может целиком прочитать публичную схему C02 через `path`. A03-FIX
добавляет постраничную проверку покрытия от нуля до EOF и выборку
публичных входов до 1024 байт за запрос и 8192 байт суммарно по запуску.
Выборка входа не считается полным чтением и не меняет защиту исходников.

Рабочий каталог `run_command` фиксирован: `cwd="."`. Неподдерживаемый
каталог даёт `ok=false`, публичное объяснение в `text` и
`data={"error":"unsupported_cwd","expected_cwd":"."}`. Фиксированный
список разрешённых команд сохранён. Другие отказы возвращают `data.error`,
например `invalid_arguments`, `unsupported_command`, `command_failed`
или `artifacts_unavailable`. Если A03-FIX остановил запрос до ToolPort,
записывается только его согласованная публичная категория (например,
`root_cwd_required`). Неуспешная публичная команда публикует событие
`command_failed` с фазой, фиксированной категорией и кодом выхода. При наличии
распознанного traceback сохраняются класс исключения, путь публичного
исходника проекта и номер строки. Для unittest поле `public_diagnostic`
содержит `visibility: "public"`, `test_path`, `test_name` и, когда строка
публичного `assertEqual` совпала, ограниченные числовые или булевы
`expected` и `actual`. Значения диагностические. Сырые stdout/stderr,
исключения, произвольные строки и данные независимого grader исключены.
Если файл прочитан частично, `data.truncated=true` и `data.next_offset` дают
точку продолжения. Для полного текста соберите непрерывный диапазон
от нуля до EOF. Последняя страница отдельно может начинаться после нуля.

После штатного завершения со статусом `failed` контроллер сохраняет
очищенный `$B03_STATE/failure-diagnostics/unverified-<run_id>.json` перед
удалением workspace. Это материалы оператора с пометкой `UNVERIFIED`,
не результат задачи и не артефакт API. Сохраняются только UUID, публичные
коды, нормализованные разрешённые аргументы, диагностика публичных команд,
публичные категории gate и диапазоны добавленных, изменённых и удалённых
разрешённых исходников и артефактов. Для файлов сверх лимита остаётся
метка об опущенных деталях. Текст
строк, stdout/stderr, содержимое запросов к модели и входы grader
не сохраняются. В журнале до 48 вызовов, до 32 KiB на запись. Каталог
доступен только владельцу. Worker удаляет записи старше 7 суток и
оставляет не больше 32 последних записей. Жёсткая остановка до обработки
ошибки может оставить задачу без записи. Для ручной очистки после
остановки worker из корня checkout:

```sh
PYTHONPATH="$PWD:$PWD/backend" backend/.venv/bin/python -c \
  'import sys; from pathlib import Path; from failure_diagnostics import prune; from workspace import external_state; prune(external_state(Path(sys.argv[1])), purge=True)' \
  "$B03_STATE"
```

Для совместимого снимка зафиксируйте SHA B04 и head PR A03, создайте
отдельный checkout и локально объедините эти два коммита по инструкции
[для совместного прогона](https://github.com/kannekikent/hackatonMTSniki/pull/24#issuecomment-7411795796).
Запишите SHA и tree SHA снимка. Сначала запускайте обычный smoke baseline,
затем `worker --real --once` и сохраните подтверждения из артефактов и событий.
`model_usage` содержит номер попытки, результат, длительность и счётчики
токенов при наличии. Приватные поля grader и приглашения модели в события
не копируются. Отдельный успешный protocol probe проверяет протокол.

После успеха smoke сформируйте демонстрационный набор в новом внешнем
каталоге:
```sh
python3.11 -B -m data_platform.generator --mode demo --output-dir "$E2E_DIR/demo"
uv run --directory backend --frozen python -m worker --register --state-dir "$B03_STATE" --dataset "$E2E_DIR/demo/dataset.json"
```
Затем создайте новую задачу и повторите реальный запуск. Сохраните оба
baseline SHA, run ID, число попыток, время и подтверждения независимой
проверки. Для теста с локальным провайдером используйте только
`GIGACHAT_CREDENTIALS` из доверенной оболочки, не включайте секрет в логи.

## B05 · рекламный ETL

Поднимите обычный локальный Compose и доверенный worker по инструкциям B03.
Существующий проект Analyst остаётся доступен. Для добавления учебного
ETL зарегистрируйте C03 baseline в том же приватном каталоге состояния.

```sh
PYTHONPATH="$PWD" uv run --directory backend --frozen python -m worker \
  --register --project ads-etl --state-dir "$B03_STATE"
curl -fsS http://127.0.0.1:5173/api/v1/projects
```

Регистрация публикует проект для постановки задач. Для выполнения нужна версия
Agent Core с реализованным профилем Data Engineer. `--real --project ads-etl`
проверяет профиль до получения задачи. Для планирования нужен `GIGACHAT_MODEL`,
для роли можно дополнительно задать `GIGACHAT_MODEL_ENGINEER`.

```sh
PYTHONPATH="$PWD" uv run --directory backend --frozen python -m worker \
  --real --project ads-etl --state-dir "$B03_STATE"
```

Оператор выбирает «Рекламный ETL» и создаёт `dev-etl-001`. Укажите
устранение точных дублей до join и идемпотентную запись дневной витрины.
Независимая проверка выполняет primary → repeat → shuffled → variant →
empty → conflict. Primary и repeat используют один живой tmpfs, результат
primary снимается до repeat. Для остальных запусков выделяется чистый том.
Конфликт требует код 2 и пустой том. Кандидат и staged CSV/JSON монтируются
только для чтения.

В `grader.json` сохраняются оба дайджеста, policy SHA и привязка
task/project/inputs/exit/output для шести случаев. Публикация дополнительно
сверяет UUID задачи и запуска платформы с этой записью. После положительного
результата доступны `daily_campaign.csv`, `metrics.json`, `report.md`,
`changes.diff` и `grader.json`. Пароли и evaluation_dir не монтируются.
Инфраструктурный прогон без модели и запуск реального A04 фиксируются отдельно.

## B06 · прогноз CTR (C05)

Запустите локальный Compose и настройте окружение доверенного worker по B03.
Сначала зарегистрируйте C04 baseline. По умолчанию используется
синтетический набор на 30 000 показов. Для другого набора передайте
`--dataset /absolute/path/to/dataset.json`. Каталог `B03_STATE` храните
вне репозитория и в домашней директории оператора с правами `0700`.

```sh
PYTHONPATH="$PWD" uv run --directory backend --frozen python -m worker \
  --register --project ads-ml --state-dir "$B03_STATE"
curl -fsS http://127.0.0.1:5173/api/v1/projects
```

В интерфейсе выберите «Рекламный ML · прогноз CTR». Укажите задачу
`dev-ml-001` с запросом исправить обучение CTR и получить воспроизводимый
прогноз. Для автономного исполнения нужен доверенный checkout Agent Core
с реализованным профилем A05 и поддержкой URL провайдера. Передайте
`GIGACHAT_CREDENTIALS` через локальное защищённое окружение, а параметры
модели задайте в той же оболочке.

```sh
export GIGACHAT_MODEL=GigaChat-3-Ultra
export GIGACHAT_BASE_URL=https://api.giga.chat/v1
PYTHONPATH="$PWD" uv run --directory backend --frozen python -m worker \
  --real --project ads-ml --state-dir "$B03_STATE"
```

Worker проверяет профиль перед claim. B06 передаёт переменные доверенному
процессу Agent Core. Сетевой клиент и обработка URL остаются в Agent Core.

ToolPort принимает публичные команды из [C05](../benchmark/docs/C05.md).

```sh
python -I -B src/train.py --data-dir data --output-dir artifacts --report-dir reports
python -I -B src/predict.py --model artifacts/model.json --features data/test_features.csv --output artifacts/predictions.csv
```

Gate выполняет в отдельных контейнерах train и predict для primary, repeat,
variant (6000), validation_shift, inference_shift, empty и single_class.
`repeat` начинает с чистого состояния и проверяет воспроизводимость.
Train получает train/validation CSV. Predict получает test features и
проверенную JSON-модель от остановленного train. Бюджет на контейнер —
1 CPU, 512 MiB, 64 PID. Время исполнения ограничено 120 с для train и 30 с
для predict. Запуски используют отдельные выходы и изолированные проекции.

После независимой проверки доступны Git-коммит, `changes.diff`, `grader.json`,
`model.json`, `feature_manifest.json`, `predictions.csv`, `metrics.json` и
`report.md`. В `grader.json` отдельно указаны канонический digest платформы,
C05 snapshot digest и SHA политики, модели и артефактов. Из интерфейса
проверенный результат можно принять или отклонить.


## B07 · экспериментальный бюджет исправлений

Штатный доверенный worker передаёт Agent Core `max_repairs=2`. Для
контрольной серии с совместимым Agent Core из FINAL-REPAIR-FIX (A03, A04,
A05) можно явно передать до пяти исправлений на задачу.

```sh
PYTHONPATH="$PWD" uv run --directory backend --frozen python -m worker \
  --real --once --project ads-analytics --state-dir "$B03_STATE" --max-repairs 5
```

Эта настройка доступна оператору через CLI worker. Бюджет
запросов к модели, таймаут задачи и требования к независимой проверке прежние.

## B08 · C06, контролируемая интеграция

C06 добавляет 15 отдельных определений в существующий каталог. Для каждой
задачи публичный ID `final-…` используется в поле `project_id` API и очереди.
При постановке платформа фиксирует описание из manifest, initial Git SHA
и правила записи. Worker проверяет связь с зарегистрированным SHA политики,
а в RunContext сохраняет семью `ads-analytics`, `ads-etl` или `ads-ml`
для существующего маршрутизатора. Dev-проекты сохраняют свои IDs и gates.

Установите минимальный архив C06 из приватной передачи в отдельный каталог
вне checkout и вне `B03_STATE`. Родительский каталог должен иметь права 0700,
целевой каталог должен отсутствовать. Архив и дерево сверяются с публичным
commitment. Разворачивайте комплект на отдельной контролируемой установке.

```sh
PYTHONPATH="$PWD" backend/.venv/bin/python -B infrastructure/unpack-c06-runtime.py \
  "/absolute/input/C06-runtime-bundle.tar.gz" "$C06_PRIVATE_PARENT/runtime"
PYTHONPATH="$PWD" uv run --directory backend --frozen python -m worker \
  --register --state-dir "$B03_STATE" --final-runtime-bundle "$C06_PRIVATE_PARENT/runtime"
curl -fsS http://127.0.0.1:5173/api/v1/projects
```

Повторная регистрация проверяет прежние привязки и сохраняет initial SHA.
В публичном API доступны идентификаторы, описания и опубликованные артефакты.
Приватный evaluator и его материалы хранятся на хосте. Контейнер получает
только проекцию своей фазы. Task-specific команды, защищённые пути и
артефакты берутся из публичных task.json/manifest. C06 использует существующие
Docker-ограничения и lease, subprocess проверки получает остаток бюджета.
Проверенные доказательства C06 хранятся в
`$B03_STATE/run-<uuid>/c06-evidence.json` с правами 0600 после публикации.
Публичный `grader.json` содержит только вердикт и связи публичных артефактов.

Текущие профили A узнают семьи проектов. Их управляемые dev-процессы ещё
требуют dev-тесты и артефакты, поэтому для автономных final-задач нужна
поддержка публичного C06 task.json в Agent Core. Контролируемая проверка
baseline запускается оператором. Полная reference/negative calibration
требует координаторского evaluator bundle и [процедуры C06](../benchmark/docs/C06.md).
Готовность к официальному benchmark определяет координатор после калибровки.
