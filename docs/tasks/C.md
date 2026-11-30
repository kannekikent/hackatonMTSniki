# Разработчик C — Data Science & Benchmark (Gemini)

План — 14 календарных дней; оценки часов ориентировочные и проверяются по фактическим лимитам. Владелец только координирует и принимает результаты. Соответствие логинов ролям не утверждено. Задачи выполняются после INIT-01; свою ветку создаёт назначенный разработчик.
Зоны: `data_platform/`, `benchmark/`. 40–50 активных часов. Работа автономными Python-модулями; Gemini CLI или чат + локальный Python/Git. Не писать агентное ядро или API. Готовые библиотеки: NumPy, Pandas, scikit-learn, CatBoost при необходимости, pytest; идеи MLE-bench/RD-Agent. Точные версии в собственном lockfile.

## C01 — схема данных и протокол (дни 1–2, 5 ч)
Проектировать пользователей (синтетические ID), кампании, показы, клики, RTB; первичные/внешние ключи, timestamps UTC, типы, бизнес-правила. Документация `data_platform/docs/`; проект baseline CTR с временным split, без утечки цели. Сформировать dev/eval разделение и критерии оценки до экспериментов. Приёмка: data dictionary, seed, project_id `ads-analytics`, `ads-etl`, `ads-ml`, allowed roots и expected artifacts, 3 примера задач, схема grader. Передать B/A через PR, изменения общих контрактов через координатора.

## C02 — генератор и Analyst project (дни 3–5, 7 ч)
Зависимости C01. Детерминированные synthetic data: configurable seed, manageable size (например 20–50k impressions), reproducible anomalies, no PII. Существующий аналитический проект с исходным кодом, README, тестами и baseline, задачи не стартуют из пустой папки. Приёмка: два одинаковых seed дают одинаковые данные; schema/integrity tests; один dev task по пропускам и независимый проверяющий script. B получает baseline template, A получает docs.

## C03 — ETL/ML baseline (дни 6–8, 9 ч)
Зависимости C01/C02. Учебный ETL проект с существующим pipeline, источниками CSV/JSON, idempotence; ML project с baseline CTR model, reproducible train/test, time-based split, fixed seed, baseline AUC/logloss. Документация и нормальные unit tests. Приёмка: проекты запускаются на CPU в sandbox с preinstalled dependencies, baseline metrics вычислены реально; по одной dev задаче каждой роли, соответствующие allowed_paths.

## C04 — grader и контрольные наборы (дни 7–9, 9 ч)
Передать минимальный рабочий grader для B05/A06 в дни 7–8; завершить наборы к дню 9. Создать `benchmark/grader.py` с согласованным контрактом, CLI JSON. Проверка не доверяет report/self-score. Для аналитики сверять результаты по независимой reference calculation; ETL — schema, rows, dedup, idempotence; ML — fixed heldout, metric threshold и запрет leakage. Candidate код запускается только в изоляции через B, никогда import/exec на host. Grader/expected data вне agent-visible checkout; black-box checks, no secrets. 15 dev задач (5 каждой роли) и 15 независимых final (5 каждой роли) целевой объём. Final manifest и ответы в отдельном закрытом хранилище, не в общем checkout. Зафиксировать hash manifest до tuning. Приёмка: good/bad fixtures, empty tests fail, malicious output not accepted, grading deterministic, final fixtures недоступны агенту. Передать B интерфейс, не эталоны A.

## C05 — dev benchmark (день 9, 4 ч)
Запустить dev задачи на фиксированной версии с чистыми workspaces. Собрать run_id, task eval ID, role predicted, duration, passed checks, result, intervention, provider calls/tokens (null если неизвестно), commit and version. Ошибки классифицировать; A/B получают только dev feedback. Приёмка: reproducible csv/json + таблица результатов, не подменять реальные результаты.

## C06 — финальные эксперименты (дни 11–12 после freeze, 7 ч)
После freeze один независимый прогон 15 задач, по 5 каждой роли. Success = правильная роль + полный обязательный gate + code/report/comment + ready без вмешательства. Все timeout/failed/abstained считаются неуспехом; ≥12/15 целевое. Зафиксировать task-level raw data, версия, модель, seed, budgets, wall-clock включая очередь отдельно от active runtime. Human baseline: одинаковая постановка, критерии, данные и чистые workspaces; целимся в все 15, минимум по одному matched сценарию каждой роли если времени мало (явно указать размер/ограничение); не использовать автора задачи по возможности; человек без агентной помощи, записывать время и качество. UX testing: несколько пользователей, одинаковый сценарий, отзывы, B фиксирует изменения. Приёмка: таблица 15/15 outcomes, агрегаты, matched comparison, honest limitations; не повторять final после tuning как независимый.

## C07 — защита (дни 13–14, 3–9 ч)
Графики по ролям, успехи/ошибки, время и качество человек vs агент, примеры выводов, описание данных и воспроизводимости. Не выдавать демонстрационные цифры за реальные. Подготовить 3 сценария совместно A/B, итоговые результаты и ограничения.

## Первый запрос для Gemini
Прочитай README.md, AGENTS.md, CONTRIBUTING.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md, docs/REQUIREMENTS.md и docs/tasks/C.md. Выполняй только C01 в ветке c/C01-data. Изменяй только data_platform/ и benchmark/. Спроектируй синтетическую рекламную среду, schemas и проекты ads-analytics/ads-etl/ads-ml, детерминированные seeds, критерии задач, protocol независимой проверки и раздельное хранение контрольных данных. Не генерируй фиктивные результаты и не меняй API/общие контракты. Дай реальные файлы и тесты, если возможно, и отчёт о решениях, зависимостях и блокерах. Выполни scope check. Если работаешь в браузерном Gemini, передай код разработчику для локального запуска и Git, не утверждай что он был запущен.
