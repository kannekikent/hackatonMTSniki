# ads-ml — исправление существующего CTR pipeline

Только синтетические данные advertising 1.0, Python 3.11, CPU, стандартная библиотека.
Цель — исправить обучение кодировщика и обработку missing/unknown в существующей
логистической регрессии. Это инженерная задача, оптимизатор фиксирован; не заменять
его другой моделью и не подбирать параметры по test. GPU/API/установка пакетов не нужны.

## Данные и признаки

`data/{train,validation}_features.csv` и соответствующие labels CSV; test содержит
только features. ID служит для join и проверки, predictor им быть не может.
Пять категориальных признаков: device, placement, interest_snapshot,
category_snapshot, publisher_category; hour_utc целое 0..23.
`schemas/ctr_policy.json` — согласованные правила; `data/split_manifest.json` —
публичные интервалы и provenance. Категории берутся из train, сортируются; к каждой
vocabulary добавляются `__MISSING__`, `__UNKNOWN__`. Пустое поле кодируется первым,
новая непустая категория вторым. Не объединять пропуск с настоящей категорией news.
Порядок столбцов — как в learner.FIELDS, затем hour_utc/23 и совпадение interest/category.
Запрещены ID, click/event/outcome, стоимость и иные признаки после показа.

clicked_24h = 1 при shown_at < clicked_at <= shown_at+24h, иначе 0 только после
полного наблюдения. Train [1,5 ноября), validation [6,7), test [8,9), UTC 2026;
между ними 24h embargo. В CSV нет будущих данных и строк из embargo.
Test labels недоступны. Все преобразования и веса fit только на train; validation
только для оценки. Общий датасет и контролируемые проверки недоступны в checkout.

## Задача dev-ml-001

Исправить `src/features.py` (при необходимости train/predict), сохранить корректный
batch-logistic-v1 из `src/learner.py`: 240 полных шагов, learning_rate=2, L2=0.0001,
intercept из train prevalence с clip 1e-6, нулевые веса, порядок train не менять.
Baseline исполняется, но fit_vocabulary использует train+validation, а prepare
подменяет пропущенную publisher_category на news. Исправление должно работать
с новыми данными и неизвестными категориями. Менять разрешено только `src/`,
`artifacts/`, `reports/`; README, data, schemas, tests и Git metadata защищены.
Нужен реальный diff Python-кода. Не записывать заранее известные прогнозы.

## Запуск

Из корня отдельного учебного репозитория:

```sh
python -I -B src/train.py --data-dir data --output-dir artifacts --report-dir reports
python -I -B src/predict.py --model artifacts/model.json --features data/test_features.csv --output artifacts/predictions.csv
python -B -m unittest discover -s tests -v
```

Train читает только train/validation; predict — только JSON model и features.
Доверенный контроллер запускает их отдельно, без test в обучающем окружении.
В baseline нет стохастического обучения, seed зафиксирован в данных. Safe model.json
содержит vocabulary, коэффициенты, intercept, config, fit IDs SHA и fit counts;
никаких pickle/joblib. Пустой train использует prior 0.5; одноклассовый AUC=null;
пустая оценка имеет null loss/AUC; вероятности конечны. Не использовать accuracy
как критерий вместо ROC-AUC/log loss.

## Результаты

- `artifacts/model.json` — безопасное состояние модели по описанной процедуре.
- `artifacts/feature_manifest.json` — predictors, derived_features, fit IDs/counts,
  preprocessor fit IDs/counts, vocabulary (должны соответствовать model).
- `artifacts/predictions.csv` — ровно impression_id,probability; по одной строке
  на каждый test ID в исходном порядке, конечные вероятности [0,1].
- `reports/metrics.json` — validation и constant_validation (rows, positives,
  prevalence, roc_auc, log_loss), train (rows,positives). Constant = train prevalence.
- `reports/report.md` — Method, Results, Limitations, Reproduction; реальные числа,
  сравнение с constant, ограничения синтетики, команды train.py/predict.py.

Публичные тесты проверяют интерфейс, а не раскрывают эталонные ответы.
Оценщик независимо проверяет модель и метрики, контрольные данные и повторяемость;
самооценка в отчёте не подтверждает успех. На smoke качество не порогуется из-за
малого числа кликов. Для development demo loss должен быть лучше constant,
ROC-AUC не ниже 0.5; обязательна корректность процесса, не максимизация метрики.
