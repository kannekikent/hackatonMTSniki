# Состояние проекта
Статус: INIT-01 завершён, PR INIT-02 объединён; технические проверки INIT-03 выполнены. INIT-04: ограничение слияний настроено, документация подготовлена отдельным PR. Приложение ещё не реализовано. Архитектура v0.1, контракты v1 сохранены.
- Репозиторий: https://github.com/kannekikent/hackatonMTSniki; основная ветка `main`.
- План: 14 календарных дней, с 1 по 14 декабря 2026 года, этапы в `docs/ROADMAP.md`. День 1 — 1 декабря 2026 года; день 14 — 14 декабря 2026 года.
- A — `lit-kostyan`, Agent Core / Codex; B — `flidwsws`, Full Stack & Infrastructure / Codex; C — `duckl1ngg`, Data Science & Benchmark / Codex. Все три разработчика используют Codex.
- Владелец `kannekikent` только координирует и принимает результаты, не разрабатывает приложение.
- Проверка INIT-02: lit-kostyan, flidwsws и duckl1ngg имеют Write. C01 назначена duckl1ngg; повторные приглашения не нужны.
- `.github/CODEOWNERS` активен в main. Это ответственность и запросы review, не разграничение Git-прав записи.
- A01, B01, C01 не начаты; первые рабочие ветки создают сами разработчики. Milestone: Foundation — Days 1–2, 1–2 декабря 2026 года.
- Классическая защита main активна: PR, 1 независимое одобрение, contracts-and-scope, отмена устаревших одобрений, разрешение обсуждений, запрет force push/удаления и обхода администратором. Ruleset Coordinator-only merge (ID 28418848) ограничивает обновления только main: bypass Repository Admin только через PR, единственный Admin — kannekikent. Разработчики сохраняют Write, merge выполняет только координатор. Auto-merge выключен.
- Блокеры разработки: подтверждение условий официального бесплатного API GigaChat и моделей, правил стороннего кода, выбор runtime после двухдневного пилота (ADR-002).
- Примерно 70% недельных лимитов — исходная оценка на начало работы. Фактические остатки и даты обновления получать у участников.
- Координатор обновляет этот файл после merge; участники ведут свои Issues.

## Первые Issues
- A01: https://github.com/kannekikent/hackatonMTSniki/issues/1; @lit-kostyan
- B01: https://github.com/kannekikent/hackatonMTSniki/issues/2; @flidwsws
- C01: https://github.com/kannekikent/hackatonMTSniki/issues/3; исполнитель @duckl1ngg
