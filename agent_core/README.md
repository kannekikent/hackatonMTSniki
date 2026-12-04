# Интеграция Agent Core A02

Точка входа синхронная и использует общие типы contracts v1.

```python
from agent_core.entrypoint import run_agent

outcome = run_agent(context, tools, emit, gate)
```

B передаёт RunContext, ToolPort, EventSink и GatePort. ToolPort исполняет
пять инструментов из docs/CONTRACTS.md в изолированном учебном checkout.
Сначала runtime получает JSON-план с общей ролью и шагами. Затем выполняет
ограниченный цикл инструментов и записывает финальный ответ в
reports/report.md через write_file. Этот путь должен входить в allowed_paths.
GatePort.check вызывается после последней записи. Успешный непустой receipt
завершает цикл. Последующих вызовов модели и инструментов в этом запуске нет.

При отрицательном gate возможны до min(context.max_repairs, 2) ограниченных
повторов общего цикла. Модель получает только факт неуспеха. Детали hidden
checks и ожидаемые ответы в контекст модели не передаются. Пустой,
некорректный или недоступный gate завершает запуск ошибкой.

Поля AgentOutcome содержат role, receipt_id, report_path и числовые метрики
model_attempts, elapsed_s, repairs при успехе. B независимо проверяет digest,
код, commit и существование артефактов перед финализацией persistent status.
Запись отчёта через ToolPort ещё не доказывает корректность пользовательской
задачи. Окончательное решение принадлежит trusted gate и worker B.

## Установка и конфигурация

Из корня checkout с Python 3.11 и uv 0.13.11 выполните

```powershell
uv sync --directory agent_core --frozen --python 3.11
```

Виртуальный проект agent_core/pyproject.toml и agent_core/uv.lock фиксируют
те же 14 runtime-зависимостей, что были проверены в A01. Импорты agent_core
и contracts доступны при запуске из корня checkout. Worker B должен иметь
эти зависимости в своём доверенном процессе. Для существующего Python 3.11
venv также поддерживается установка старого точного набора

```powershell
python -m pip install -r agent_core/spikes/requirements-a01.lock
```

Секрет GIGACHAT_CREDENTIALS задаётся локально в окружении доверенного worker.
В PowerShell 7 используется скрытый ввод

```powershell
$env:GIGACHAT_CREDENTIALS = Read-Host -MaskInput 'Authorization key GigaChat'
```

Настройки моделей и лимитов

| Переменная | Значение |
|---|---|
| GIGACHAT_MODEL | Точный ID общей модели и модели планирования |
| GIGACHAT_MODEL_ANALYST | Переопределение analyst, также модель планирования при отсутствии общей |
| GIGACHAT_MODEL_ENGINEER | Переопределение engineer |
| GIGACHAT_MODEL_ML | Переопределение ml_engineer, совместимо с корневым .env.example |
| GIGACHAT_CA_BUNDLE_FILE | Путь к доверенному PEM CA, если требуется |
| GIGACHAT_TIMEOUT_SECONDS | HTTP timeout отдельного этапа, по умолчанию 30 секунд |
| GIGACHAT_MAX_RETRIES | От 0 до 3 повторов после 429/5xx, по умолчанию 2 |
| GIGACHAT_MAX_TOKENS | Бюджет генерации одного ответа, по умолчанию 4096 |
| AGENT_MAX_CONTEXT_BYTES | Предел JSON-запроса вместе с функциями, по умолчанию 65536 байт |
| AGENT_MAX_TOOL_RESULT_BYTES | Предел результата инструмента в истории, по умолчанию 8192 байта |

Значения моделей берутся из фактического get_models и бесплатной квоты
аккаунта. Неявных модельных ID и платных fallback нет. Дополнительные
GatewaySettings можно задать при создании ModelGateway для тестирования
адаптера. Для обычного run_agent параметры берутся из окружения.
max_calls, timeout_s и max_repairs берутся исключительно из RunContext.

## Гарантии и границы

Все ModelGateway в одном процессе используют общий lock. B запускает один
worker для одного Freemium-проекта, как предусмотрено архитектурой.
Межпроцессная координация относится к worker B. Ожидание lock и retry
учитываются в timeout_s. Каждая попытка генерации, включая неуспешную,
резервирует max_calls до обращения к SDK. OAuth является частью этой
операции. model_attempts считает попытки генерации, а не сетевые HTTP-пакеты.

SDK обслуживает OAuth, хранит и обновляет токен. Проверка TLS включена явно.
Обычный SDK chat автоматически повторяет запрос после 401. Поэтому адаптер
применяет get_token и официальный gigachat.api.chat.chat_sync. Встроенные
retry отключены. После 401/403 повторов нет. Сетевые тайм-ауты и ошибки TLS
также завершают текущий запуск. Повторяются только 429 и 5xx с ограниченным
exponential backoff и общим бюджетом.

Для обновления HTTP timeout в соответствии с оставшимся бюджетом адаптер
использует свойства _client и _auth_client SDK 0.2.4. Эта совместимость
закреплена транспортным regression-тестом. Обновление SDK требует его прогона.

Отмена проверяется перед и после каждой границы модели, инструмента и gate,
при ожидании lock и во время backoff. Синхронные ToolPort и GatePort не имеют
метода прерывания в contracts v1. B обязан ограничивать их время и прерывать
sandbox при отмене. Runtime отклоняет поздний результат и не возвращает
успех после deadline. HTTPX timeout ограничивает сетевые этапы, а общий
deadline проверяется между OAuth и генерацией и после возврата SDK.

Контекст при достижении лимита завершается context_limit_exceeded. Старые
сообщения не удаляются, поэтому связи function_call и function сохраняются.
Большой результат ToolPort заменяется ограниченным JSON с truncated=true.
Модельный ответ ограничен 16384 символами сериализованного сообщения.
Аргументы инструмента ограничены 32768 байтами. Runtime проверяет имена,
точный набор аргументов, типы, относительные пути и разрешённые записи.
B остаётся владельцем реальных root/path checks, защиты symlink, hidden
данных и ограничений команд в sandbox.

События используют EventKind. model_usage записывается для каждой попытки,
включая ошибку. prompt_tokens, completion_tokens и total_tokens равны
реальным значениям SDK или null при отсутствии данных. Аргументы, ответы
модели, tool data и сообщения исключений в события не копируются. PLAN
содержит очищенные шаги. Из данных и контекста удаляются известные ключи,
OAuth-токены и значения чувствительных переменных окружения. B должен
предоставлять только разрешённые источники и очищенные tool results.

## Проверки

Из корня checkout после uv sync в Windows выполните

```powershell
& agent_core/.venv/Scripts/python.exe -m unittest discover -s tests -v
& agent_core/.venv/Scripts/python.exe -m unittest discover -s agent_core/tests -v
```

В Linux используется agent_core/.venv/bin/python. Offline-тесты подменяют
провайдер только внутри agent_core/tests и не требуют credentials.

Отдельный live smoke нового production gateway делает одну попытку
генерации без повторов и проверяет ответ A02_OK

```powershell
$env:GIGACHAT_MODEL = 'GigaChat'
$env:GIGACHAT_CA_BUNDLE_FILE = 'C:\certs\trusted-ca.pem'
& agent_core/.venv/Scripts/python.exe -m agent_core.provider.smoke
```

При этом реальные модель и тариф должны быть подтверждены оператором.
Smoke проверяет адаптер. Полноценное выполнение ML-задачи через порты B
оценивается при последующей интеграции и разработке специализированных агентов.

## A03 · Data Analyst

Точка входа run_agent и contracts v1 сохранены. ads-analytics получает
профиль agents/analyst с исследованием README/schema/source/data,
редактированием существующего analyze.py, sandbox-тестами и отчётом.
Инструкции основаны на публичном README C02 и не содержат эталонных
численных ответов. Все значения должны вычисляться из входных данных.

Маршрутизация использует решение модели и возможности проекта вместе.
Неоднозначная задача даёт ambiguous_task, несовместимая роль или
supported=false дают unsupported_task, неизвестный проект —
unsupported_project. Для ads-etl и ads-ml возвращается определённая роль
и controlled failure role_not_implemented. Их профили — точки расширения
следующих этапов. Специализация реализована только для аналитика.

B передаёт Task.project_id=ads-analytics, allowed_paths с src/ и reports/,
подтверждённый baseline SHA и реальные ToolPort/GatePort B03. Для
полноценного dev-analytics-001 требуются работающие Docker/PostgreSQL,
материализованный registry C02 и доверенная финализация B03. Используйте
CLI worker B03 из infrastructure/README.md с зависимостями agent_core и
backend в доверенном Python 3.11. Конфигурация credentials, CA и моделей
совпадает с A02. Секреты остаются только в доверенном worker.

Приёмка требует настоящего изменения src/analyze.py, двух артефактов,
receipt_id, execution_verified=1 и fixture_mode=0. Оценочные данные,
исходники grader и expected_role модели недоступны. После успешного gate
runtime завершает работу без дополнительных изменений кандидата.

Repair-контекст содержит ограниченные действия из публичных категорий
проверки. Check.detail, неизвестные имена hidden checks и ожидаемые
значения не копируются. B03 сейчас возвращает общий trusted_verification
при отказе, поэтому агенту доступны рекомендации проверить CLI, артефакты
и реальные exit codes. Подробности он получает через свои инструменты.

Отдельный opt-in диагностический live-прогон запускается из корня checkout
командой python -m agent_core.agents.analyst.probe. Он использует production
ModelGateway с максимум 8 последовательными попытками, публичные README
и src/analyze.py и явно тестовый read-only ToolPort. Запись и исполнение
недоступны, инструкции аналитика на редактирование не используются, gate
не вызывается. Успех протокола требует успешных полных read_file для обоих
файлов, доставки обоих результатов в успешный запрос модели и финального
ответа diagnostic_complete. TOOL_FINISHED с ok=false, один read_file или
исчерпание бюджета не считаются успехом. product_e2e=false, результат
подтверждает только protocol roundtrip. AgentOutcome остаётся неуспешным,
так как кандидат и trusted receipt здесь не создаются. Полноценный
E2E выполняется отдельно через B03 с положительным независимым gate.
Для многошагового редактирования анализатора B может задать
GIGACHAT_MAX_TOKENS=4096. Это новый default для генерации полного анализатора
вместо 1024 A02. Версии SDK и остальных зависимостей не изменены. Лимит
не гарантирует достаточную длину произвольного файла и задаётся явно при
необходимости для выбранной модели.
При length-ответе runtime возвращает контролируемый отказ, а не выполняет
обрезанный вызов инструмента. Все попытки входят в общий max_calls.

При read_file с data.truncated=true либо усечении результата runtime
помечает файл неполным. До полного повторного чтения запрещены изменения,
запуск команд и финализация. Контекст не сокращается путём удаления
истории, при превышении лимита возвращается context_limit_exceeded.
ToolPort v1 не содержит offset/limit для чтения частями. В B03 read_file
возвращает только первые 4000 байт. Если публичный файл больше этого
лимита, B должен обеспечить полное ограниченное чтение либо согласовать
пагинацию с координатором. A не читает workspace в обход ToolPort.

Пошаговая инструкция совместного запуска и набор подтверждений находятся в
[A03-INTEGRATION.md](A03-INTEGRATION.md).
