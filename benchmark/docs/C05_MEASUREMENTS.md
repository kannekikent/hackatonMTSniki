# C05 development measurement

Trusted CPU reference procedure; это не sandbox/агентный запуск и не final benchmark.
Python 3.11.18, seed 20261205, 6000 impressions / 300 users / 12 campaigns;
train 4000, validation 1000, test 1000, на test 32 positives.

Две независимые процедуры reference training: 1.1331s и 1.1326s на этой машине.
Model JSON SHA256 обоих:
`6cd564254964d9cf35a5fb44667606e63057f091a54731d4d8d0eb51f713f6b6`.
JSON probability-vector SHA256 обоих:
`89048c9c04d42a8fb63b5f82d17968708655883d3d1e70a0329640bcb6b06a2d`.
Это hash encode(list[float]), не predictions.csv file hash.

Независимые test ROC-AUC 0.676297778926, log loss 0.135061503979;
constant train-prevalence ROC-AUC .5, loss 0.141678320561.
На этом seed фиксированный development quality gate проходит. Дополнительные
семена, реальные данные и итоговая выборка 15 задач этим не проверены.
Порог .5 AUC/strict improvement vs constant объявлен в C04 до C05 измерения;
не подгонялся по этому набору. Public default seed не секретный holdout;
реальный B gate использует новый приватный seed и отдельное evidence.

Воспроизведение в trusted platform process: Config(seed=20261205, impressions=6000,
users=300, campaigns=12) -> generate -> ml_data.views -> ml_training.reference
дважды; scores из benchmark.ml_reference по evaluator-owned test labels.
Никогда не использовать эту процедуру или результаты в agent checkout/KB.
