# A05 — ML Engineer

Зависимости: A03-EXECUTION-FIX PR24 и общий механизм/структурные проверки A04.
Профиль ads-ml использует публичные C04/C05 interfaces без изменения контрактов.
README, feature policy, advertising schema, split manifest, features/learner/train/
predict и public tests читаются полностью. Только публичные train/validation labels;
test labels запрещены. Замороженный learner.py нельзя менять. Новых зависимостей нет.

Runtime после изменённого source сам вызывает train, predict и public unittest
через ToolPort. Защиты source/AST/read coverage/budget/cancellation/TLS сохранены.
Модель исправляет preprocessing/training/inference и строит отчёт. Runtime читает
model/manifest/metrics/report и bounded sample predictions, проверяет train-only
provenance, согласованность model/manifest, конечность весов и диапазоны метрик.
Это структурные public checks, не независимый quality gate. Prediction sample
не считается полным чтением CSV или доказательством покрытия ID. Для полного
покрытия/heldout ROC-AUC/log loss используется только независимый C05 gate.
Вся выборка samples (input+predictions) ограничена8192B; source/JSON32768B,
context65536B. Превышение лимитов даёт controlled failure, без удаления native history.

B06 появился во время разработки: PR34, SHA576b16ceb90267e1394781812a8a478c1f1f32b0;
в main пока не включён. Его опубликованные PUBLIC_TRAIN/PUBLIC_PREDICT совпадают
с A05, cwd и optional -I/-B совместимы. Controller.agent_env передаёт GIGACHAT_*
только trusted process. public_phase разделяет train inputs и test-feature inference
и связывает модель с source revision/digest. Это read-only проверка интерфейса;
совместный runtime/Sandbox E2E и подтверждение B ещё не выполнены.
Интерфейс A готов к ToolPort v1; следующие требования к B должны быть подтверждены:
- public argv из README: train.py --data-dir data --output-dir artifacts --report-dir reports;
- predict.py --model artifacts/model.json --features data/test_features.csv --output artifacts/predictions.csv;
- public unittest discover; cwd=".", optional python -I/-B;
- train environment не видит test features/labels; inference не видит labels;
- безопасная передача JSON model между окружениями, artifact text reads с UTF-8 pagination;
- независимые receipt/digest, C05 trusted collection, exact ID coverage, verified commit и публикация.
A не включает backend support, не монтирует данные и не обходит неподдержанный B06.
До подтверждения B/координатора совместимость и настоящий ML E2E не заявляются.

Оператор после B06 пересобирает worker, регистрирует исходный ads-ml, задаёт
Ultra/base URL, max_calls30/timeout1200/max_repairs2 и выполняет свежую dev-задачу.
Не предоставлять готовое features.py или hidden labels. Нужны реальные source diff,
commands, model/predictions/manifest/reports, независимый положительный receipt,
execution_verified1/fixture_mode0, verified candidate commit и publishing.
Live probes отложены пользователем до получения ключа владельцем аккаунта.
