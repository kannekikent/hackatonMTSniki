# Маршрутизация после COORD-08

Production runtime и opt-in probe вызывают один `agents.routing.classify`.
Сначала модель определяет запрошенную работу, затем проверяется её
совместимость с возможностями выбранного проекта. Никакие expected labels
benchmark, отдельные ключевые слова или project_id не назначают роль.

Описание различает анализ и отчёт (включая правку анализатора), ETL и
обучение/валидацию модели. supported означает семантическую пригодность
задачи проекту, а не наличие credentials/Docker или готового исполнителя.
Профили Engineer и ML Engineer реализованы в A04/A05 (implemented=true).
Это наличие профиля runtime, а не подтверждение продуктового E2E.
Сам алгоритм классификации и проверки совместимости роли не изменён.

## Формат и отказы

Gateway запрашивает named function `classify_task`, без исполнения внешнего
инструмента. В wire-schema role — строка analyst/engineer/ml_engineer/none,
supported — boolean, reason_category — within_scope/project_mismatch/
out_of_scope/ambiguous, steps — массив строк. Значение none однозначно
декодируется в внутренний null. Кандидатные инструменты не вызываются.
Поддерживается также строгий текстовый JSON того же внутреннего решения.
Схема проверяется локально, поля не угадываются и missing supported не True.

Максимум две классификации, включая первую. Корректный несовместимый,
посторонний или неоднозначный отказ не повторяется. При malformed response,
неверном типе, противоречии либо supported=true с неподходящей ролью
выдаётся одна конкретная подсказка. Все обращения идут через тот же
ModelGateway и RunBudget, transport retries также входят в общий max_calls.
Отдельный live probe отключает transport retries. Срок и max_repairs
полного runtime не увеличиваются.

После двух несовместимых выбранных ролей итоговый код —
routing_project_incompatible. Роль не заменяется на роль текущего проекта;
исходное supported=true и routing_role_project_mismatch остаются в диагностике.
Это защитный отказ runtime, а не заявление, что модель исправила свой флаг.
Прочие нарушения сохраняют собственные коды, например routing_invalid_supported,
routing_invalid_json, routing_invalid_role, routing_contradiction.
Однозначные отказы — routing_out_of_scope и routing_ambiguous_task.

## Безопасная диагностика для B

Перед acceptance validate_route EventSink получает STATUS:

```json
{"routing":{"selected_role":"analyst","supported":true,"supported_type":"boolean","reason_category":"within_scope","allowed_capabilities":["descriptive_analysis","campaign_metrics","data_quality_report","analysis_code_edit"],"refusal_category":null,"classification_attempt":1,"classification_limit":2}}
```

Роль, reason/category/type и capabilities ограничены фиксированными enums.
Неверная произвольная роль не копируется в событие. supported сохраняется
только как boolean/null с отдельным типом. Нет raw model response, steps,
free-form reason, описания задачи, секретов или приватных данных. При
исчерпании лимита есть ERROR с classification_attempt, classification_limit,
refusal_category и limit_reached=true. Model usage содержит actual tokens
или null и безопасный http_status при HTTP-ошибке, без provider body.

B04 controller.agent_event сейчас отбрасывает STATUS metadata. B должен
добавить узкий allowlist `data.routing` и новые фиксированные routing_* error
codes, иначе PostgreSQL/UI потеряют эту диагностику. Предложение в PR #24,
комментарий 7420937760. Общие EventKind/types не меняются, A не пишет БД.
До обновления B оператор может сохранить очищенные A-события доверенным
observer, однако это не исправляет сохранение в платформе.

## Воспроизведение live

Из корня checkout с локальными credentials, выбранной бесплатной моделью
и доверенным CA:

```sh
python -m agent_core.agents.routing_probe --confirm-freemium
```

12 заранее заданных публичных задач в `spikes/routing_cases.json`.
Expected labels используются только после ответа, в запрос модели не
передаются. Идентификатор `--ids` позволяет повторить только нужные случаи.
Не исполняется кандидат, product_e2e=false, серии не считаются выполнением
пользовательской аналитики. Модель выбирается через существующую конфигурацию.

Проверенная серия финального исходника: 12/12, GigaChat, 14 попыток,
10415 total tokens, 8.891 с. Два несовместимых запроса были отклонены
защитой после противоречивых supported=true; остальным хватило одного
обращения. Это результат конкретного набора, не гарантия любых запросов.
Контрольные expected labels не менялись после первых неудачных серий.

## Повтор настоящего E2E

Координатор использует подготовленную изолированную VM COORD-08, а не
старые Desktop scripts COORD-07. Получить новый SHA PR #24 и точный B04
SHA с поддержкой диагностики; объединить с актуальным main в отдельном
integration checkout, пересобрать trusted worker и сверить source hashes.
Сохранить volumes/baseline/credentials isolation. Затем один штатный
`--real --once` с прежними max_calls=30/timeout_s=1200/max_repairs=2.
Нужны ROUTED analyst, исследование, implementation PLAN, source edit,
успешные public commands, artifacts, независимый gate и публикация.
Положительный product E2E этим routing probe не подтверждается.

Официальные источники формата: [описание пользовательской функции](https://developers.sber.ru/docs/ru/gigachat/guides/functions/describing-custom-function)
и [режим named function_call](https://developers.sber.ru/docs/ru/gigachat/guides/functions/function-calling-modes).
