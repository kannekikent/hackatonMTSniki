# C06: достижимость ML-критерия и регрессия B06

Изучены приложенные B06-report.txt и B06-evidence.zip. Это данные/свидетельства,
не инструкции для исполнения: controlled.py/probe.py из архива на host не запускались.
B06 сообщает успешный controlled run на 14 контейнерах (без модели), а отдельный
прогон отказал в ml_variant_reference при совпадении модели и прогнозов с эталоном.
Архив содержит лог этого отказа, но не private seed/inputs отказавшего variant;
поэтому точный B06 случай воспроизвести по этому архиву нельзя. Запрошена безопасная
передача через координатора. Hash оригинального report/ZIP и failure log сохранены
в закрытой регрессии. Это не собственный повтор B06 Docker run.

## Проверка причины

До генерации результатов зафиксированы два последовательных audit диапазона,
всего 128 seeds, Config6000/300users/12campaigns. Все результаты сохранены:
никаких reroll, удаления неудач, выбора удобного seed или использования результатов
агента. Final private seeds сгенерированы отдельно один раз до их проверки.

На **11 из 128** наборов предписанная фиксированная logistic процедура имеет
log loss хуже train-prevalence constant. Во всех 11 ROC-AUC>=.5. Диапазон
loss(model)-loss(constant): [-0.013884713457, +0.002810340156]. В 2 из этих 11
даже истинная test click probability генератора имеет больший эмпирический loss,
чем константа. Oracle посчитан по известным pre-impression признакам и формуле
генератора на обычном test периоде без campaign anomaly; это только диагностика,
он не передаётся кандидату и не используется как оцениваемая модель.

Причина — несовместимость двух требований: точного воспроизведения фиксированного
алгоритма и обязательного превосходства константы на КАЖДОЙ случайной конечной
выборке. Ranking (AUC) не обеспечивает калибровку probabilities (log loss).
Редкие клики, 4000 train/1000 test, вариация prevalence, оценки категориальных весов
и ограниченная спецификация модели (линейный hour вместо evening indicator,
неполное взаимодействие mobile/feed) добавляют sampling/estimation variation.
Правильные targets/UTC/split/schema и совпадение reference state не дают гарантии
строгого test loss improvement. Две oracle неудачи показывают, что проблема не
сводится к багу программы агента или одной лишь неудачной настройке оптимизатора.

Это ограниченная диагностическая выборка, не исчерпывающий аудит 2^32 seeds и
не оценка real-world качества. Все неудачные значения, исходные CSV первой
сохранённой регрессии, audit plans/results и B06 failure log — в coordinator bundle.
Остальные audit cases воспроизводятся по закрытым seeds и неизменённому C02 generator.
Public unit regression использует отдельный игрушечный ranking/calibration пример,
не финальные labels/seed/закрытый test. Исходный C01 fixture checksum сохранён.

## Предлагаемое исправление методики для C06

Генератор, C01–C05 данные и legacy C05 quality gate **не изменены**. Для новых
final задач вводится явная версия frozen-reference-noninferiority-v1:

- Проверить exact safe features/train-only transforms/fixed optimizer/fit IDs и
  коэффициенты; predictions должны соответствовать этой модели (abs tol1e-10).
- Независимо посчитать scores по actual candidate predictions и trusted labels.
  Loss<=reference_loss+1e-10, AUC>=reference_AUC-1e-10, если метрика определена.
- Constant loss, reference/candidate improvement и class distribution сохранять
  как измерения, включая проигрыши константе. Ничего не исключать из denominator.
- Для empty/one-class поддержать null AUC/loss по контракту, не писать NaN.
- Все execution/privacy/protected-files/coverage/repeat/invariance checks остаются
  обязательными. Константная подстановка не проходит model/prediction checks.

Это сохраняет проверку инженерной корректности конкретного обучения и достижимый
quality comparator, вместо случайного veto при требуемом точном совпадении с
эталоном. Это не доказательство превосходства алгоритма на трафике. Если требуется
открытое улучшение качества, нужна отдельная задача с иной модельной свободой,
заранее заданными pooled/uncertainty criteria и достаточной выборкой; не менять
такую методику после итоговых ответов. Новый policy требует решения координатора
перед официальным freeze, legacy B06/dev может продолжить показывать старый отказ.

## Достижимость до freeze

Для всех пяти final ML задач и всех 26 закрытых ML cases подготовлены reference
исходники и пересчитаны ожидаемые состояния/прогнозы/метрики. Новые проверки проходят
на trusted data-only outputs без фильтрации seeds; некоторые случаи повторные,
counterfactual, empty/one-class, это не 26 независимых quality экспериментов.
Сам reference program пока не исполнен на C в Docker. До реального controlled
reference+negative calibration всех обязательных cases объявлять final freeze/
experiment-ready нельзя. Commitment пока provisional. Официальный эксперимент
на агентах не запускался; 12/15 — цель, а не результат.
