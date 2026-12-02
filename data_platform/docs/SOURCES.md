# Методологические источники и зависимости C01

Прочитаны непосредственно полезные файлы по зафиксированным commits, без установки/копирования фреймворков. Дата проверки: 1 декабря 2026 года. Далее — наши проектные решения по мотивам источников, а не заявления о совместимости с их API.

| Проект / версия | Изученные файлы | Что используем как метод |
|---|---|---|
| [MLE-bench](https://github.com/openai/mle-bench/tree/507f92e1138bb6e40dac5c6ee7a6758e6424bf97), `507f92e1138bb6e40dac5c6ee7a6758e6424bf97` | [mlebench/grade.py](https://github.com/openai/mle-bench/blob/507f92e1138bb6e40dac5c6ee7a6758e6424bf97/mlebench/grade.py), competition aerial-cactus-identification/grade.py, [environment/grading_server.py](https://github.com/openai/mle-bench/blob/507f92e1138bb6e40dac5c6ee7a6758e6424bf97/environment/grading_server.py), LICENSE | Раздельные submission/answers, внешняя проверка формата и пересчёт результата. Наш evaluator изолирован и fail-closed; HTTP grading server не копируем. |
| [RD-Agent](https://github.com/microsoft/RD-Agent/tree/484776c211e4fbbeef03e0ec00d6bbee7362a4f4), `484776c211e4fbbeef03e0ec00d6bbee7362a4f4` | [rdagent/core/experiment.py](https://github.com/microsoft/RD-Agent/blob/484776c211e4fbbeef03e0ec00d6bbee7362a4f4/rdagent/core/experiment.py), core/evaluation.py, scenarios/data_science/experiment/experiment.py, LICENSE | Эксперимент как snapshot workspace + задача + измеренный feedback, фиксация попыток и времени. Наш цикл ограничен RunContext; framework и его зависимости не нужны C01. |
| [MLAgentBench](https://github.com/snap-stanford/MLAgentBench/tree/5d71205cc20a8e95d43aa7cb7120e89ca3323e31), `5d71205cc20a8e95d43aa7cb7120e89ca3323e31` | [MLAgentBench/eval.py](https://github.com/snap-stanford/MLAgentBench/blob/5d71205cc20a8e95d43aa7cb7120e89ca3323e31/MLAgentBench/eval.py), benchmarks/house-price/scripts/eval.py, LICENSE | Сценарий с начальным проектом, независимая метрика submission vs answer, trace/время/промежуточные шаги. Host import проверок из этого примера не переносим в исполнение candidate. |

У всех трёх указанных версий LICENSE = MIT; MLE-bench отдельно исключает внешние datasets/files из лицензии кода, MLAgentBench содержит placeholder copyright. Не используем их данные, код, snippets или тексты заданий; заимствование только методологическое, поэтому vendored LICENSE/NOTICE не добавляются. При реальном переносе кода на следующих этапах сохранить нужные LICENSE/NOTICE и записать объём/изменения по docs/SOURCES.md проекта. Правила хакатона остаются отдельным gate координатора.

## Фактические зависимости

Runtime target Python 3.11, [Python license](https://docs.python.org/3.11/license.html) PSF-2.0. C01 использует json, datetime, uuid, hashlib, math, pathlib, argparse, re и unittest стандартной библиотеки; внешних Python-пакетов нет. `data_platform/dependencies.lock.json` фиксирует пустой third-party набор; точную patch-версию Python каждого запуска записывать в отчёт. Не заявлять, что библиотеки установлены/проверены, если они только рассматриваются.

Для C02/C03 рассматриваются NumPy/Pandas (BSD-3-Clause), scikit-learn (BSD-3-Clause), CatBoost (Apache-2.0), pytest (MIT), Faker (MIT). Это кандидаты из задания, а не зависимости C01 и не выбранные версии. Устанавливать/фиксировать точные версии и транзитивный lock только после выбора реально используемого инструмента и smoke test на Python 3.11. Большая модель, платный API и загрузка чужого dataset C01 не нужны. Внешних вызовов GigaChat и ML-экспериментов C01 не выполняет.

## C02 runtime

C02 также использует только Python 3.11 standard library, сторонние зависимости не добавлены. Все тесты запущены непосредственно на Python 3.11.18 (PSF-2.0). Локальная переносимая сборка и проверенный SHA256 задокументированы в [C02](C02.md); интерпретатор не хранится в Git. Контейнерный образ для execution фиксирует B03.
