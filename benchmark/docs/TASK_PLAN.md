# Публичная отладка и закрытый контроль

В `tasks/dev.json` ровно три задания C01, по одному для каждой роли. Каждое имеет eval ID, Task-поля, начальное состояние с конкретным дефектом/входом, allowed paths, acceptance, artifacts и независимый способ проверки. В C02 dev-analytics-001 runnable: baseline и минимальный независимый grader реализованы. ETL/ML остаются design_only до C03/C04. Точный execution/proof протокол: [C02](../../data_platform/docs/C02.md). `specs.runtime_task` проецирует только общий Task v1; runtime UUID задаёт B, ожидаемая роль не является подсказкой router.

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
