# Независимая оценка: протокол C01 и реализация C02

## Контракт без изменений v1

C02 реализует этот интерфейс для dev-analytics-001; ETL/ML/final остаются C04. Точные команды и границы B03: [C02](../../data_platform/docs/C02.md).

```python
grade(task_id: str, candidate_dir: Path, evaluation_dir: Path) -> dict
```

`task_id` здесь — eval ID (например dev-etl-001), не UUID Task/run. B хранит trusted соответствие runtime UUID → eval ID. `candidate_dir` — неизменяемый snapshot учебного репозитория после проверки diff/типов файлов/allowed paths. `evaluation_dir` — отдельное доверенное хранилище manifest, эталонных данных и проверок. Оно расположено вне репозитория платформы, вне candidate и его родителей/детей; B/C проверяют realpath и запрещают пересечение. Нельзя брать grader/manifest из candidate, импорта по его sys.path или переданной агентом команды.

Возврат строго:

```json
{
  "passed": false,
  "checks": [{"name": "required_artifacts", "passed": false, "detail": "Missing required artifact"}],
  "metrics": {}
}
```

Это пример формы ошибки, не результат прогона. `checks` — именованные уникальные проверки; passed = bool(checks) AND all(check.passed). Пустые проверки не проходят. Metrics — только конечные JSON-числа, без bool/NaN/Infinity. Для неопределимой AUC значение опускается, причина — в check/detail (если AUC обязательна, check падает). Произвольные поля/receipt/status от кандидата не принимаются. `validate_grade_result` проверяет только структуру существующего контракта; доверие к происхождению обеспечивает B. Telemetry с null хранится отдельно от числовых metrics.

CLI C04 планируется как `python -m benchmark.grader --task-id ... --candidate-dir ... --evaluation-dir ...`; единственный JSON в stdout, диагностика в stderr без приватных значений. Предлагаемые exit codes: 0 прошёл, 1 корректная оценка с failed checks, 2 ошибка инфраструктуры/протокола. B в любом случае проверяет exit code, форму и passed; ни один exception/timeout не становится успехом. В C02 реализованы CLI-аргументы, JSON stdout, exit 0/1 для passed/failed и exit 2 для ошибок аргументов; инфраструктурные/небезопасные данные дают failed check, не успех.

## Три домена доверия

1. **Agent workspace / execution.** Только учебный baseline, разрешённые данные/документация и собственные артефакты. B запускает код через отдельный одноразовый контейнер: non-root, read-only rootfs, no network, dropped capabilities, no-new-privileges, лимиты CPU/RAM/PID/времени и ограниченный writable candidate/tmpfs. Никаких platform source, ключей, grader, evaluation_dir, host paths или Docker socket.
2. **Candidate execution при gate.** B фиксирует snapshot и повторяет predefined train/analysis/ETL команды в отдельном execution-контейнере без grader/ответов. Проверки с новым входом передают только необходимые публичные по схеме признаки, никогда labels. ML fit получает только train/validation; predict получает features, labels остаются у evaluator. Не загружать pickle/joblib или модель кандидата на host/evaluator с ответами. Если нужна загрузка модели, она происходит исключительно внутри execution-контейнера без приватных данных.
3. **Trusted evaluator.** Отдельный процесс/контейнер с неизменяемым grader и приватным evaluation_dir. Получает только ограниченные data-only CSV/JSON результаты из остановленного execution-контейнера. Никакого import/exec/subprocess(candidate), pytest из candidate или автоматического discovery candidate-плагинов на основной ОС. Даже parse выполняется с ограничением ресурсов и строгой схемой: отбрасывать symlinks, traversal, special files, архивы, лишние/повторяющиеся ID, JSON duplicate keys, нечисловые/нефинитные вероятности. Начальные предлагаемые лимиты: 32 MiB на output-файл, 128 MiB суммарно, 1 MiB на report, JSON depth 32, timeout 120s на проверку; B/C уточнят по measured C02 размерам до freeze. Не извлекать произвольные архивы.

Snapshot передаётся read-only, outputs копируются только после завершения execution; перед принятием receipt B повторно сверяет digest, чтобы исключить подмену. Обязательные тесты/проверки живут в trusted образе, а не в редактируемом candidate. Файлы expected/report/metrics кандидата никогда не определяют эталон. Публиковать только очищенные сообщения (название проверки/обобщённая причина); не выводить final labels, строки, seeds, expected values или приватные пути через feedback. Не открывать агенту eval ID с привязанными эталонами/expected_role.

## Независимые проверки по ролям

Analyst: evaluator сам строит reference counts/CTR/missingness по неизменяемым данным, не вызывает функцию из candidate. Сверяет суммы по кампаниям, нулевые знаменатели, окно метки; читает структурный metrics артефакт и отчёт. Код воспроизводимо запускается в изоляции. Ручное литературное качество отчёта можно оценить отдельно, но success требует объективных проверок.

Engineer: независимая canonical normalization/dedup/aggregation; точный schema и row-level diff. Два запуска на одном источнике и перестановка входных строк должны дать одинаковые canonical output bytes; конфликт PK обязан завершиться явной ошибкой без частичного обновления. Проверять реальные outputs и exit codes, а не заявление idempotent=true.

ML Engineer: grader выравнивает predictions по ID, проверяет exact coverage/finite [0,1], пересчитывает ROC-AUC/log loss по собственным labels; сравнивает с frozen baseline. Проверяет provenance allowlist и временные границы через trusted harness и black-box perturbations, а не только feature_manifest. Тесты leakage включают изменение outcomes при неизменных features, обучение на train без будущих IDs и новый prediction-only набор. Статический поиск имён колонок сам по себе недостаточен. Финальный test один раз после выбора по validation. Smoke threshold в dev-ml-001 — диагностический, не требование улучшить полноценную ML-модель в C01.

Перед готовностью C04: good/bad/data-only malicious fixtures, отказ при пустых checks, отсутствие зависимостей от порядка файлов, одинаковые результаты двух независимых оценок, отказ при edited tests/нет code diff, symlinks/oversize/path traversal, changed digest и недоступность private mounts/сети из candidate. В C02 добавлены data-only unit tests для большинства перечисленных отказов и evidence binding; настоящий secure runner/контейнерные проверки остаются B03. Положительные fixtures не означают исполнение candidate.

## Полный успех и метрики прогона

Task success = правильная автоматически выбранная роль + все обязательные проверки + изменённый код + report + реальный commit + trusted receipt финального digest + автоматический tracker comment и ready_for_review + отсутствие вмешательства человека. Grade.passed — только часть этого условия. B создаёт GateReceipt по каноническому контракту, сохраняет transition/comment атомарно; human accept/merge не включён в автономное выполнение. Timeout, provider error, failed, cancelled, abstained и отсутствие артефактов — неуспех, остаются в знаменателе.

Trusted B journal сохраняет на каждую попытку: run_id, runtime_task_id, eval_id (закрытая часть), phase, expected/predicted role, base_commit_sha, candidate_digest, code commit, grader version/hash, dataset/manifest/image hashes, provider/model id, seed reference, budgets, outcome и intervention. Время: UTC queued/started/finished плюс monotonic elapsed; отдельно queue_seconds, active_seconds, wall_seconds (от постановки до терминального состояния, включает очередь), gate_seconds. Не использовать время, сообщённое кандидатом.

Итерации: model_calls (реальные provider requests, включая retry), tool_calls, experiment_attempts (запуски train/ETL/analysis по журналу), gate_calls и repairs = max(0,gate_calls-1). Изначально до 30 model calls, 1200s и 2 repairs по RunContext v1; превышение завершает попытку, не даёт бесконечного repair-loop. Общее время и затраты учитывать и для неуспехов.

Tokens: input/output отдельно, только provider usage; если недоступно — null. Model cost: null, пока нет достоверного usage/тарифа; известный бесплатный вызов можно записать 0 с источником тарифа и валютой. Хранить pricing_date, currency и provider source отдельно; не суммировать разные валюты и не представлять неизвестную стоимость нулевой. Ни C01, ни fake/mock тесты не являются реальными GigaChat экспериментами.

Итог: число успехов / все 15 final задач, показатели по каждой роли (5 задач), wall/active время и итерации (для всех попыток и отдельно успешных), доступность usage/cost. Цель ≥12/15, а не заранее заявленный результат. Один frozen independent run, не best-of-many. Отдельно matched human baseline: одинаковые данные/условия/время старта/критерии, чистый workspace, без агентной помощи; желательно не автор задачи. Цель 15 сравнений, минимум по одному каждой роли с явным n=3 и ограничениями. Повторный запуск после исправлений — новая версия/отдельный результат, не прежняя независимая оценка.

## Freeze и разделение dev/final

Public dev разрешает читать тесты/ответы для отладки. В C01 опубликованы только постановки и критерии, без решений. Final: C создаёт независимый набор, labels, эталоны и проверки во внешнем закрытом хранилище, доступном только evaluator. Не использовать игнорируемую папку внутри платформы как доказательство изоляции. В публичном репозитории нет final manifest даже без labels. B монтирует только разрешённые inputs, копирует только agent-visible файлы, не использует symlinks в private data.

Публичный хэш обязательства manifest+версии grader фиксируется до tuning; само содержимое, seeds/answers скрыты. После dev исправлений freeze commit/image/model/budgets выполняется перед первым final прогоном. Ни A, ни оцениваемые агенты не получают final feedback для дообучения/тюнинга. После final выдаются aggregate и очищенные причины; разбор приватных заданий — только после завершения заявленной независимой оценки. C01 этот набор не создаёт и хэши не выдумывает.

## Открытые вопросы A/B

- B: подтвердить передачу immutable snapshot и раздельный candidate execution / evaluator; realpath/mount/output лимиты и atomic artifact transfer. Digest алгоритм остаётся ответственностью B02; его не переопределяем здесь.
- B: согласовать CLI exit codes и маппинг eval ID → runtime UUID, базовые SHA учебных репозиториев и фильтр копирования файлов. Запускать только runnable ads-analytics; ETL/ML design_only не запускать.
- A: подтвердить отсутствие expected_role/eval metadata в prompt, журналирование plan/calls/repair и передачу только sanitized gate feedback.
- A/B: согласовать определение experiment_attempts и provider usage/cost null; grader не пишет backend status. Общих изменений контрактов C01 не требует.
