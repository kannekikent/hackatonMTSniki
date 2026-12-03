# План 1–14 декабря 2026: COORD-05

Все даты — Asia/Yekaterinburg. A @lit-kostyan — Agent Core, B @flidwsws — платформа/Sandbox, C @duckl1ngg — данные/benchmark; координатор @kannekikent принимает и объединяет PR, продуктовый код не пишет.

На 3 декабря main `86be01c`: A01/A02/B01/B02/C01/C02 и COORD-02/03/04 уже MERGED. Полные SHA и Issues — [PROJECT_STATE.md](../PROJECT_STATE.md). Контракты v1/ADR-002 действуют; отдельного dev branch нет.

| Окно | A | B | C | Контрольная точка |
|---|---|---|---|---|
| 1–2 декабря, выполненная база | A01 | B01 | C01 | Реальный tool-call/continuation, платформа, схемы/fixture |
| К 3 декабря, MERGED | A02 | B02 | C02 | Production gateway/runtime, DB/API/leases, generator/template/grader; ещё не E2E |
| 3 декабря | A03 постановка/port tests | B03 начало, interface/registry/evidence handoff | Помощь с C02 evidence и материализацией; C03 постановка | Согласованные интерфейсы и безопасный план Legion, без интернет-публикации |
| 4 декабря, целевое окно | Analyst specialization | Workspace/ToolPort/настоящий Sandbox/adapter; negative tests | Handoff grader к реальным controlled runs | Реальный код в candidate, запрет Windows/LAN/secrets; без claims полного E2E до gate/finalizer |
| 5 декабря, предзащита | A03 на настоящем GigaChat | Ранний минимум trusted gate/finalization B05 в текущем scope #18, UI human review | C02 grade fixture_mode=0, execution_verified=1 | Первый local Analyst E2E, verified commit/report/comment и решение человека |
| 6–8 декабря | A04/A05, расширение A06 | B04/B05 развитие | C03 ETL/ML baseline + C04 graders | Три роли, реальные baseline metrics, полный gate |
| 9 декабря | A06 integration | B05/B06 | C04/C05 dev benchmark | Интегрированный MVP и реальные dev outcomes |
| 10–11 декабря | A07 исправления | B07/B08 fixes и UX | Dev feedback, подготовка независимой оценки | Freeze commit/images/models/budgets до первого final run |
| 11–12 декабря после freeze | Стабильная версия | Стабильная версия | C06 independent final + matched human comparison | Не менее 15 final задач, 5 на роль; цель >=12/15, не заранее объявленный результат |
| 13–14 декабря | Демо/защита | Демо/защита | C07 результаты/ограничения | 3 разных live сценария, честно маркированный резерв |

## Зависимости и порядок приёмки

A02+B02+C02 → согласование C02 materialization/registry и двух snapshot hashes → B03 safety/tools/real execution evidence и ранняя финализация → A03 на обновлённом main → local E2E. C03 может разрабатываться параллельно, но handoff Analyst до 5 декабря имеет приоритет; ETL/ML baseline не заменяет эту передачу. C03 → A04/A05 и C04 расширение; A06+B05+C04 → три настоящих сценария/MVP.

Минимальный Analyst grader уже перенесён из C04 и реализован C02. Не ждать C04 для первого Analyst; не считать data-only fixtures полноценным исполнением. Issue B03 #18 сейчас включает независимую проверку и минимум trusted finalization/UI review; весь будущий B05 этим не объявляется готовым. Подробная [матрица третьей волны](WAVE3_INTEGRATION.md), [checklist демонстрации](DEMO_ACCEPTANCE.md).

Каждый новый PR — от свежего main. Девять CI contexts и независимый approve должны пройти на текущем PR snapshot; отдельно координатор включает оставшиеся восемь required по инструкции, не ослабляя защиты. Слияние выполняет только координатор. При независимых PR предпочтительно принять B03 перед A03; C03 принимается отдельно, после обновления собственной ветки и проверки scope.

## Внешний доступ, риски и резерв

Legion используется и для личной работы: общий лимит Linux среды до 6 GiB/6 vCPU и ориентир 50 GB. Подготовка WSL/VM не равна доказанному Sandbox. Нельзя открывать доступ в Internet до принятого local E2E, isolation/auth/queue/recovery gates. [LEGION_PREP.md](LEGION_PREP.md) содержит фактический preflight и шаги, которые ещё предстоит выполнить.

Если к 5 декабря отсутствует обязательное звено, показать фактический blocker и отдельно запись ранее принятого запуска, если она существует. Не выдавать fake/запись за live, не публиковать недостроенный API для компенсации отставания. Можно сокращать украшения UI, pgvector, handoff и необязательные компоненты, но не изоляцию/trusted gate/коммит/отчёт/человеческую приёмку.

Final manifest/answers — вне agent-visible storage, hash commitment до tuning. Freeze перед C06, после просмотра final feedback не повторять тот же набор как независимый. При изменении версии результаты разделять. Резерв времени/квот проверяется фактически у участников; прежняя оценка «70%» больше не используется как плановый ресурс.
