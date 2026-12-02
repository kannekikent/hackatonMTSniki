# Состояние проекта

Обновление COORD-04, 2 декабря 2026: актуальный main `4360230abd2bde3e19a215fe81b97778524fa77d` — MERGED PR #16 (COORD-03), head `2415da5dc26afb57822ae8ad5d065178607415cf`. PR #13 COORD-02 ещё OPEN; в нём сохранены архитектурные документы и согласуется CI с уже принятым COORD-03. PR #14 B02 и #15 C02 пока OPEN, ниже их реализация не называется MERGED. Текущая проверка COORD-04 выполняется на фиксированных B02/C02 SHA через локальные CI snapshots, без публикации их кода. Результаты — COORD-04-report.txt; исторический срез COORD-02 ниже относится к состоянию до #16.

Срез COORD-02: 2 декабря 2026, Asia/Yekaterinburg. Проверены GitHub PR, Issues, Actions, ancestry main; исходный main `8d9a921b2a2feb5f3e79f43389d70536679ebd95`.

ACCEPT — результат принят координатором (основание: задание COORD-02); MERGED — GitHub подтверждает merge и commit входит в main; IN PROGRESS — текущая выданная задача, не подтверждение готового кода. Открытый Issue сам по себе не доказывает начало реализации.

| Задача | Приёмка | Интеграция | PR | Merge SHA |
|---|---|---|---|---|
| A01, GigaChat tool-call/continuation | ACCEPT | MERGED | [#7](https://github.com/kannekikent/hackatonMTSniki/pull/7) | `d2d775bd13a6bb468398c035435fb65b2b262bd7` |
| B01, API health/UI/PostgreSQL/Compose | ACCEPT | MERGED | [#8](https://github.com/kannekikent/hackatonMTSniki/pull/8) | `8d9a921b2a2feb5f3e79f43389d70536679ebd95` |
| C01, схемы/fixture/benchmark specifications | ACCEPT | MERGED | [#6](https://github.com/kannekikent/hackatonMTSniki/pull/6) | `0102aa9936515b39bf7d2d3046ca26e0b0383228` |

INIT-01/02/03/04 завершены в пределах bootstrap/governance. PR #4/#5 также MERGED. Принятых, но не объединённых PR при проверке нет; открытых PR до COORD-02 не было. A01 Issue #1 остался открыт после merge #7 — административное расхождение, не отсутствие принятого кода.

Координатор подтвердил приёмку: A01 — 35 тестов Python 3.11; B01 — 30 тестов с общими и реальный Docker smoke; C01 — 45 тестов с общими. Это данные приёмки, не новые прогоны COORD-02. Старый PR B01 описывает недоступный Docker daemon; последующая успешная приёмка дана заданием, публичного комментария с новым протоколом в #8 на момент проверки нет. Новые фактические прогоны — COORD-02-report.txt и Actions.

## Текущие задачи

| Статус | Задача / исполнитель | Срок и результат |
|---|---|---|
| IN PROGRESS (выдана) | [A02 #9](https://github.com/kannekikent/hackatonMTSniki/issues/9), @lit-kostyan | 3–4 декабря: SDK adapter, bounded runtime, run_agent, offline tests; зависит от A01 и ADR-002 |
| IN PROGRESS (выдана) | [B02 #10](https://github.com/kannekikent/hackatonMTSniki/issues/10), @flidwsws | 3–4 декабря: migrations, API, worker/lease, digest; зависит от B01 |
| IN PROGRESS (выдана) | [C02 #12](https://github.com/kannekikent/hackatonMTSniki/issues/12), @duckl1ngg | 3–5 декабря: generator, runnable ads-analytics, dev task и минимальный независимый Analyst grader; зависит от C01 |

Решение координатора: минимальный Analyst grader переносится из C04 в C02 без изменения contracts v1. C04 сохраняет ETL/ML, private final и полный набор. ADR-002 принят: официальный SDK, собственный последовательный runtime, один поток; LangChain/LangGraph/OpenHands пока не используются.

## Ограничения и зависимости

В main нет run_agent, task API/worker, ToolPort, Docker Sandbox, рабочего baseline и grader/finalization. C01 design_only нельзя запускать как готовый учебный проект; validate_grade_result проверяет формат, не качество. B01 Compose — платформа, не sandbox. Существующий CI на main запускал общие contracts/scope; последний run [46899546426](https://github.com/kannekikent/hackatonMTSniki/actions/runs/46899546426) — success. На этом историческом срезе checks ещё поставлялись COORD-02; позже их усиленная реализация принята через COORD-03 PR #16. Не возвращать старый CI из #13 поверх принятого.

A02+B02+C02 необходимы, но недостаточны: A03 Analyst требует B03 workspace/ToolPort/Sandbox; для ready нужен минимум B05 trusted gate, digest binding, commit/report/artifacts/comment и review API. Эти части нужны к 5 декабря; подробности в [checklist](docs/INTEGRATION_CHECKLIST.md). Открытые вопросы — [audit](docs/COMPATIBILITY_REVIEW.md). Контракты v1 не менялись.

Ключ только у оператора; CI без GigaChat credentials/live requests. Не подтверждены транспортные метрики/usage и намеренные live ошибки A01. Условия бесплатного доступа/требования к моделям — отдельное подтверждение координатора. Final manifest и ответы не созданы и не должны быть доступны агенту.

## Контрольные точки

- 5 декабря 2026: следующий milestone — настоящий Data Analyst e2e для предзащиты, с независимой проверкой и результатом пользователю. API допустим до готовности results UI; mock не считается успехом.
- 6–8 декабря: остальные роли; 9 декабря: интегрированный MVP и dev benchmark.
- 10–11 декабря: исправления до freeze; 11–12: независимая оценка после freeze; 13–14: защита. Требования трёх ролей и 15 final задач сохраняются.

Защита main прочитана через API: contracts-and-scope остаётся обязательной; active ruleset Coordinator-only merge #28418848 существует. COORD-02 не меняет protection/rulesets и не выполняет merge. Общий срок 1–14 декабря, владелец kannekikent только координирует. Квоты участников неизвестны; реальные квоты текущей сессии — в отчёте с временем измерения, не прежняя оценка 70%.

C02 #12 создан @duckl1ngg параллельно с COORD-02 (рабочая ветка c/C02-analytics, срок исполнителя 4 декабря). Первоначальный координаторский #11 закрыт как дубликат #12, не как выполненная задача; #12 назначен duckl1ngg. A02 #9 и B02 #10 созданы координатором.
