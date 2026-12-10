# Независимая оценка C02–C05

`dev-analytics-001` и ads-analytics — runnable. C03 добавляет dev-etl-001/c03-execution-v1; C04/C05 — dev-ml-001/c05-execution-v1 с раздельными train/predict projections. Все три dev задания runnable. Общий интерфейс v1 сохранён:

```python
grade(task_id: str, candidate_dir: Path, evaluation_dir: Path) -> dict
```

```sh
python -B -m benchmark.grader --task-id dev-analytics-001 --candidate-dir /absolute/candidate --evaluation-dir /absolute/trusted-eval
python -B -m unittest discover -s benchmark/tests -v
```

CLI: единственный JSON в stdout, exit 0 = прошёл, 1 = не прошёл, 2 = неверные CLI-аргументы. Grader читает только ограниченные data-only файлы, пересчитывает counts/CTR/campaigns независимо, проверяет защищённые пути и source diff. Ни import, ни исполнение Python кандидата в нём не используются.

Полноценный проход требует внешних свидетельств контролируемого исполнения из trusted evaluation storage. execution.stage_inputs экспортирует только входы; execution.collect_execution принимает результаты **уже завершённых sandbox-запусков B**. Это API доверенного контроллера, не tool агента и не host executor. Без таких свидетельств заранее записанные ответы не проходят.

Локальные положительные тесты используют **доверенные fixtures результатов**, fixture_mode=1, execution_verified=0; обычная materialization запрещает этот режим. Ни реальный GigaChat, ни B03 sandbox здесь не имитируются. Для настоящего gate B обязан принимать только fixture_mode=0, execution_verified=1, все checks и финальный digest по общему контракту.

- [Точные инструкции A/B и границы C02](../data_platform/docs/C02.md).
- [C03: ETL inputs, repeat state и evidence](../data_platform/docs/C03.md).
- [C04: рабочий ML-проект](../data_platform/docs/C04.md).
- [C05: независимый ML gate и точный B protocol](docs/C05.md).
- [15 final families, готовность и matched human-agent experiment](docs/FINAL_PROTOCOL.md).
- [Общий протокол и финальная оценка](docs/EVALUATION.md).
- [План 15 dev + 15 final](docs/TASK_PLAN.md).

Grader, исходники платформы, policy, эталоны, execution receipts и evaluation_dir не копируются и не монтируются в agent workspace или в execution-контейнер. Готовых исполняемых final задач сейчас 0/15: final_plan.json — план, не benchmark results. Python-пакетов сверх стандартной библиотеки нет; lock: data_platform/dependencies.lock.json.

## C06

[15 task contracts](final_manifest.json), [baseline Git SHA](final_baselines.json), [private commitment](final_commitment.json). [C06 integration/readiness](docs/C06.md), [quality regression](docs/C06_QUALITY.md), [matched experiment](docs/C06_EXPERIMENT.md). Реальных sandbox-verified final задач пока 0/15; closed пакеты локально у координатора, в Git не входят. Официальный эксперимент не разрешён и не запускался.
