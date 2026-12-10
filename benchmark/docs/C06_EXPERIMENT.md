# C06 — matched human/agent protocol

Официальный эксперимент ещё не разрешён и не начат. Сначала coordinator review
private bundle, реальная reference/negative calibration, соглашение о ML policy,
B integration и freeze. Provisional commitment не считается выполнением этих шагов.

1. Зафиксировать все 15 task IDs, public descriptions/initial SHA, inputs/evaluator/
   bundle/image/driver hashes и scoring policy. Проверить каждую положительную
   reference и минимум два negative programs в настоящем Docker. Сохранить failures,
   не менять seed для прохождения. Публиковать только commitments/readiness.
2. Каждый человек и агент получает один и тот же task-specific baseline, public
   data/schema/docs/tools, CPU image и hidden evaluator. Человек без генеративного
   AI, по возможности не автор задания; указать опыт. Новая независимая workspace
   на задачу, решения/сессии друг друга недоступны. Координатор заранее фиксирует
   balanced порядок ролей/сложности, seed порядка хранится отдельно от task seeds.
3. Общий active wall 1200s (включая tools/gate/repairs), 1CPU/512MiB/64PID,
   максимум 2 repairs/3 gate calls. Агент <=30 model calls. Queue latency отдельно,
   budget не сбрасывается между проверками. Человеку model tokens/cost=null.
4. Успех binary: правильная роль, реальный source diff, сохранены protected paths,
   все mandatory checks, обязательные artifacts, fresh trusted evidence и final
   canonical B02 digest/commit/ready status, без ручного исправления решения.
   Само passed grader без B finalization/routing не является автономным успехом.
5. В denominator всегда 15: failed/timeout/cancelled/abstained/wrong role/manual
   intervention остаются в таблице. Не выбирать только успешные задачи/сеансы.
   Цель >=12/15 без ручного ремонта пока не является результатом.
6. Trusted logs: task/base/source/bundle/checker/image versions, participant/session,
   UTC start/end, queue/active/gate/full wall, attempts/repairs, число/тип ручных
   вмешательств, routing, checks, artifact completeness/hashes/digests, model calls,
   input/output tokens и cost только по provider telemetry. Отсутствие usage=null,
   не ноль; стоимость только при известном usage/тарифе. Не копировать скрытые
   inputs/expected values/raw diagnostics в agent feedback; только public failure.
7. Отчёт: paired pass/fail на всех 15, breakdown по роли и difficulty (2/2/1),
   paired time-to-pass (неуспех цензурирован лимитом), median/IQR, качество/полнота
   артефактов и все вмешательства. Не сравнивать время лишь успешных случаев.
   Сохранять raw task-level results для trusted review, публиковать sanitized aggregates.

Ограничения: n=15 мало; задачи синтетические и связаны общими проектами/компонентами,
порядок обучения влияет на результаты, один человек/одна модель не представляют
популяцию. Повторные и counterfactual cases внутри одной задачи не являются
независимыми задачами. n=3 pilot нельзя представлять как 15. Метрика ML качества
не заменяет проверку training process и автономности. После feedback нельзя
продолжать tuning на том же final как на независимом holdout: нужна новая версия
и новые условия, не только seed. Все изменения после freeze записываются с причиной;
официальный результат старой версии сохраняется, не стирается.
