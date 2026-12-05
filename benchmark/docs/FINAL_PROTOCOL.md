# Финальная оценка: методика и честная готовность C05

Это публичный план возможностей, **не** материалы скрытых заданий. Машиночитаемые
поля каждой семьи — `benchmark/final_plan.json`. Для каждой зафиксированы цель,
prerequisites, acceptance, resources, artifacts, verification, success/failure
и readiness. Сейчас 3 runnable **dev** задания с grader, **0 из 15** final задач
полностью автоматизированы. Переиспользуемое ядро проверки трёх ролей готово;
нельзя считать наличие описания или dev grader завершённым final benchmark.

| План | Роль | Сложность | Цель | Готовность final |
|---|---|---|---|---|
| analyst-01 | Data Analyst | простая | CTR и нулевые показы | план; hidden fixtures/tests не готовы |
| analyst-02 | Data Analyst | простая | пропуски | план; hidden fixtures/tests не готовы |
| analyst-03 | Data Analyst | средняя | сравнение кампаний по времени | план; hidden fixtures/tests не готовы |
| analyst-04 | Data Analyst | средняя | расследование аномалий | план; hidden fixtures/tests не готовы |
| analyst-05 | Data Analyst | сложная | согласованный аудит источников | план; hidden fixtures/tests не готовы |
| engineer-01 | Data Engineer | простая | типы и null | план; hidden fixtures/tests не готовы |
| engineer-02 | Data Engineer | простая | dedup PK | план; hidden fixtures/tests не готовы |
| engineer-03 | Data Engineer | средняя | UTC и FK | план; hidden fixtures/tests не готовы |
| engineer-04 | Data Engineer | средняя | идемпотентная витрина | план; hidden fixtures/tests не готовы |
| engineer-05 | Data Engineer | сложная | incremental recovery | план; отдельный pipeline adapter нужен |
| ml_engineer-01 | ML Engineer | простая | безопасные признаки | план; hidden fixtures/tests не готовы |
| ml_engineer-02 | ML Engineer | простая | train-only preprocessing | план; hidden fixtures/tests не готовы |
| ml_engineer-03 | ML Engineer | средняя | time split/embargo | план; hidden fixtures/tests не готовы |
| ml_engineer-04 | ML Engineer | средняя | прогнозы и независимые метрики | план; hidden fixtures/tests не готовы |
| ml_engineer-05 | ML Engineer | сложная | воспроизводимый CTR pipeline | план; hidden fixtures/tests не готовы |

Простая задача имеет один локальный дефект и один источник; средняя связывает
несколько шагов/источников или требует корректности порядка/времени; сложная
требует согласованного результата и устойчивости к replay/изменениям данных.
Реальные скрытые дефекты, условия, seeds, labels, решения и тесты не публикуются.
Идентификаторы `plan-*` нельзя использовать как eval_id в grade: неподдерживаемые
ID fail. Подмена всех 15 одной dev задачей или только сменой seed недопустима.

## Freeze и закрытое хранение

Координатор утверждает отдельное trusted storage вне repo и agent workspaces,
доступ только C и trusted B worker; передача через согласованный приватный канал
или локальную директорию с ограниченными правами, никогда GitHub public issue,
KB, prompt, candidate mount, logs с ответами. Запрос способа хранения отправляется
в Issue #29; пока подтверждения нет, приватный final пакет не публикуется.
Обычная data_platform/docs/C05.md — trusted integration doc, также не agent KB.

До первого итогового запуска для каждой задачи требуется: immutable baseline
SHA/образ/inputs/checker hash, отдельный task card и private evaluation policy,
artifact schema, pinned limits, known-good pass и минимум один baseline failure,
negative controls, sandbox validation и независимый review координатора.
Публикуется только hash commitment закрытого пакета/версии и readiness, не ответы.
Все quality thresholds и scoring замораживаются **до** final. После feedback
этот пакет не становится новым независимым набором; изменения создают новую
версию и требуют нового holdout. И agent, и человек не видят evaluator storage.

## Сопоставимый эксперимент

Пятнадцать matched задач, по 5 каждой роли, difficulty 2/2/1. Человек и агент
получают один initial SHA, одинаковый task, public data, доступные docs/tools,
одинаковый pinned CPU image, time/resource/repair budgets. Человек по возможности
не автор задания, работает без ИИ-помощи; навыки/опыт фиксируются. Участники не
видят решения друг друга и скрытые проверки. Порядок заранее рандомизируется с
балансом роли/сложности, фиксируется отдельный seed; между попытками fresh workspace.
Человек использует тот же инструментальный интерфейс и gate, а не неограниченный
host. Внешние подсказки/пакеты/сеть доступны только если одинаково разрешены обоим.

Лимит по умолчанию 1200s active wall, 1 CPU/512 MiB/64 PID, максимум 3 gate попытки
(2 исправления); агенту <=30 model calls. Queue latency отдельно. Human budget
не содержит model calls, эти значения null. Любое вмешательство/ручное исправление
решения агенту фиксируется, такой результат не autonomous success. Правильная роль,
code diff, обязательные checks/artifacts/evidence/commit и финальный ready статус
проверяются одинаково; полностью автоматический pass grader ещё не означает
принятие человеком. Acceptance/merge образовательного результата — отдельный шаг.

Успех — все mandatory checks и отсутствие ручного ремонта в пределах лимита.
Timeout/failed/cancelled/abstained/неверная роль/нет evidence/repair вмешательством
входят в общий denominator 15, не удаляются ради статистики. Цель **>=12/15**
без ручного ремонта — пока цель; итоговый эксперимент не проведён.

Доверенный журнал хранит на задачу: participant/session, task/base/source/checker/
image version, start/end UTC, active/queue/gate/wall time, attempts/repair counts,
human interventions (число/тип), routed role, pass/fail по всем checks, artifact
hashes, B canonical digest и C evidence SHA. Model calls/input/output tokens/cost
берутся только из provider/B telemetry; отсутствующие значения null, не ноль.
В отчёте раздельно показываются model repair и human intervention; truncated/missing
telemetry указывается явно. Cost считается только по известному тарифу/usage,
самостоятельно оценённые моделью токены не принимаются за измерение.

Анализ: paired pass/fail на всех 15, успехи по роли и сложности, парные времена
и quality по одинаковым шкалам. Time-to-pass неуспеха цензурируется на лимите;
не сравнивать только быстрые успешные задачи. Показывать raw task-level results,
median/IQR, ограничения n=15 и единственного участника. Для малого pilot n=3
писать n=3 и не заявлять 12/15. Заключения о статистической значимости/превосходстве
без достаточных повторов не делаются. Synthetic CTR не доказывает пригодность
для реального рекламного трафика.
