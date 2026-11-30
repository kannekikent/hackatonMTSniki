# Состояние проекта
Статус: INIT-01 завершён; INIT-02 — подготовка командного PR, ожидает независимого review и merge. Приложение ещё не реализовано. Архитектура v0.1, контракты v1 сохранены.
- Репозиторий: https://github.com/kannekikent/hackatonMTSniki; основная ветка `main`.
- План: 14 календарных дней, этапы в `docs/ROADMAP.md`. Дата дня 1 пока не подтверждена.
- A — `lit-kostyan`, Agent Core / Codex; B — `flidwsws`, Full Stack & Infrastructure / Codex; C — `ezz`, Data Science & Benchmark / Codex. Все три разработчика используют Codex.
- Владелец `kannekikent` только координирует и принимает результаты, не разрабатывает приложение.
- Проверка INIT-02: lit-kostyan и flidwsws имеют Write; ezz приглашён с Write, принятие нужно проверить. До принятия запись ezz в CODEOWNERS может не работать; после принятия проверить назначение C01.
- Активный `.github/CODEOWNERS` вступает в силу для main после merge. Это ответственность и запросы review, не разграничение Git-прав записи.
- A01, B01, C01 не начаты; первые рабочие ветки создают сами разработчики. Milestone: Foundation — Days 1–2, без произвольной календарной даты.
- Защита main на момент подготовки отсутствует. После независимого review и merge INIT-02 координатор включает защиту по `docs/REPOSITORY_GOVERNANCE.md`; INIT-02 не объединяется автоматически.
- Блокеры разработки: подтверждение условий официального бесплатного API GigaChat и моделей, правил стороннего кода, выбор runtime после двухдневного пилота (ADR-002).
- Примерно 70% недельных лимитов — исходная оценка на начало работы. Фактические остатки и даты обновления получать у участников.
- Координатор обновляет этот файл после merge; участники ведут свои Issues.

## Первые Issues
- A01: https://github.com/kannekikent/hackatonMTSniki/issues/1; @lit-kostyan
- B01: https://github.com/kannekikent/hackatonMTSniki/issues/2; @flidwsws
- C01: https://github.com/kannekikent/hackatonMTSniki/issues/3; исполнитель @ezz, назначение после принятия приглашения
