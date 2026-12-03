# Публичная отладка и закрытый контроль

В `tasks/dev.json` ровно три задания C01, по одному для каждой роли. Каждое имеет eval ID, Task-поля, начальное состояние с конкретным дефектом/входом, allowed paths, acceptance, artifacts и независимый способ проверки. В C02 dev-analytics-001 runnable: baseline и минимальный независимый grader реализованы. C03 добавляет runnable dev-etl-001; ML остаётся design_only до отдельного C04. Точный execution/proof протокол: [C02](../../data_platform/docs/C02.md). `specs.runtime_task` проецирует только общий Task v1; runtime UUID задаёт B, ожидаемая роль не является подсказкой router.

| Открытый ID | Проект | Задача | Результат |
|---|---|---|---|
| dev-analytics-001 | ads-analytics | Кампании, CTR, missing publisher_category | src code, reports/report.md, reports/metrics.json |
| dev-etl-001 | ads-etl | Dedup до join, идемпотентная дневная витрина CSV/JSON | src code, daily_campaign.csv, report, metrics |
| dev-ml-001 | ads-ml | Удалить leakage, train-only preprocessing, time split | src code, predictions.csv, feature_manifest.json, report, metrics |

Для ETL точная мутация открытого raw-входа описана в JSON: два повтора первой отсортированной строки impressions и один повтор первой clicks. Конфликтующий дубль — отдельный отрицательный case. Для ML дефект clicked_24h существует только в dev training view будущего baseline, а не в C01 каноническом fixture. Исходники/данные/тесты защищены по project.json, разрешены только src/artifacts/reports согласно роли. Полные исходные структуры и wire-схемы outputs — `data_platform/docs/PROJECTS.md`.

## План расширения dev до 15, C04

| Роль | 001 (C01 дизайн) | 002 | 003 | 004 | 005 |
|---|---|---|---|---|---|
| analyst | CTR и пропуски | Нулевые кампании/знаменатели | Аномальный дневной сдвиг | Зрелость кликов/поздние события | Проверяемый итоговый отчёт |
| engineer | Exact dedup/idempotence | CSV/JSON type normalization | UTC/датовые витрины | Конфликтующие PK/quarantine | Схема, FK и повторная загрузка |
| ml_engineer | Leakage/time split | Missing/unseen categories | Constant vs logistic baseline | Train-only feature pipeline | Воспроизводимый tuning/coverage |

Это направления, не дополнительные готовые задачи. До runnable задания C02/C03 фиксируют baseline SHA и стартовый failing test, C04 — trusted reference, budget, критерии, good/bad candidates и фактическую воспроизводимость. Каждая задача требует изменения кода, не только переписывания отчёта. Параметры/пороги выбираются до соответствующего измерения и записываются в manifest.

## Final: минимум 15, по 5 ролей

Закрытый набор охватывает те же компетенции для сопоставимости, но другие постановки, дефекты, входные распределения и временные интервалы. Он не является копией dev с заменой seed; не публикуются конкретные ID/данные/тесты/ответы или recipes восстановления. Размер, balanced role quotas, единые budgets, objective acceptance и правила freeze публичны; содержимое хранится во внешнем trusted evaluation storage.

C фиксирует manifest и SHA256 обязательства **до tuning**. Freeze оцениваемого commit/runtime/model/image перед первым final запуском в C06. Один свежий checkout на каждую задачу, без общих writable данных; все 15 исходов входят в отчёт, успех целевой ≥12. Невозможность API/инфраструктуры не вычёркивает задачу из знаменателя. Human baseline и пользовательские отзывы хранятся отдельно, не подменяют final success. Финальные результаты, secure runner B03, полноценные ML-модели и эксперименты не входят в C01/C02.

## Актуализация C03: объём и сложность финального контроля

Runnable dev: dev-analytics-001 и dev-etl-001; dev-ml-001 пока design_only. C03 ETL реализует одну ремонтную задачу (dedup + idempotence), не все будущие дефекты в одном задании. P0 Analyst и ETL execution/proof описаны в [C03](../../data_platform/docs/C03.md). Ниже — только публичная методология; конкретные final условия, данные, expected outputs и seeds остаются вне репозитория и agent KB.

Final сохраняет 15 задач: по 5 analyst/engineer/ml_engineer. Для каждой роли предполагается 2 простых, 2 средних и 1 сложная задача, чтобы общий процент не определялся одним типом. Уровень фиксируется до запуска: простой — один локальный дефект/один источник и прямой критерий; средний — два связанных преобразования или несколько источников/инвариантов; сложный — временные/межтабличные ограничения или качество модели с воспроизводимым baseline. Не более двух независимых дефектов в одной ремонтной задаче; объём исходников, источников, строк и критериев записывается в закрытый manifest.

| Роль | Покрываемые компетенции (5 семей, не конкретные final задания) | Объективная приёмка |
|---|---|---|
| analyst | missingness; CTR кампаний/нулевые denominator; временные окна; обоснованные аномалии; итоговый воспроизводимый анализ | Independent counters/суммы/доли, evidence анализа на контролируемых входах, корректный report с доказуемыми выводами |
| engineer | нормализация типов/null; PK dedup; UTC/окна; связность источников; идемпотентная витрина | Exact schema/row-level reference, FKs/time/money, повтор и перестановка данных, отсутствие частичного результата при ошибке |
| ml_engineer | допустимые признаки; time split/embargo; train-only preprocessing; reproducible baseline; улучшение/coverage predictions | Независимые ROC-AUC/log loss на heldout, зафиксированные до final пороги, leakage/provenance checks, полный набор валидных прогнозов |

До freeze для каждого task требуются: immutable baseline SHA с осмысленно работающей начальной программой, один подтверждённый baseline failure, known-good/known-bad cases, deterministic dataset hash, точный artifact schema, allowed roots, mandatory checks, ресурсы и воспроизводимый способ запуска в B03. Для ML численные пороги выставляются только после настоящего baseline; C03 не выдумывает AUC/log loss. Пустая/недоступная проверка не заменяется успехом.

Сопоставимость: единый frozen commit/model/image/provider configuration; изначально RunContext budgets 1200s/30 calls/2 repairs. Все timeout/failed/cancelled/abstained и ручные вмешательства входят в denominator. Успех требует правильной роли, source diff, всех обязательных checks, code/report/commit/comment/ready и отсутствия человека. Цель требований проекта — ≥12/15; это не заявленный результат. Token/cost берутся только из доверенного журнала, unknown=null, время queue/active/gate/wall отдельно.

Human baseline: тот же initial SHA, постановка, данные, критерии, инструменты и лимит времени, отдельные чистые workspaces; без агентной помощи и по возможности не автор задания. Порядок задач/сессий заранее балансируется по роли и сложности, протоколирует начало/конец и вмешательства. Цель — все 15 matched задач; если доступно только по одной каждой роли, явно n=3, без обобщения на 15. Сравнивать paired pass/fail, время/качество по одним критериям, показывать неуспехи и ограничения выборки, не только время успешных случаев.

Dev и final разделены данными, дефектами и формулировками, а не только сменой seed. C хранит закрытый manifest, tests/answers/labels, фиксирует публичное hash commitment до tuning. После dev исправлений freeze до первого final; после feedback final не превращается в новый независимый набор. Candidate видит только task inputs, никогда grader/reference/evaluation_dir. Реальный task-level evidence требует B03; unit data fixtures с fixture_mode=1 не являются агентными экспериментами.

ML: в C03 сохранён фундамент C01/C02 (manifest, allowlist, временные границы/embargo, план dev-ml-001), но runnable training, train-only preprocessing implementation и измеренные метрики требуют отдельного существенного изменения. Предложение координатору — отдельный C04 после ETL, без смешения нового ML-кода с C03.
