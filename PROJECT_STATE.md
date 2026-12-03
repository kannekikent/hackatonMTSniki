# Состояние проекта

Срез COORD-05: 3 декабря 2026, Asia/Yekaterinburg. Актуальный проверенный main `86be01ce2cc0267eeb4cc588d2dc12747420bac8`. Git ancestry и GitHub PR/Issues/checks проверены, старые CI-аудиты не повторялись.

ACCEPT — принятие координатором (для A02 также APPROVED kannekikent на head fec2226); MERGED — подтверждённый merge SHA в main; OPEN/выдана — задача к работе, не доказательство завершённой реализации.

| Задача | Статус | PR | Merge SHA |
|---|---|---|---|
| A01, настоящий SDK tool-call/continuation | ACCEPT / MERGED | [#7](https://github.com/kannekikent/hackatonMTSniki/pull/7) | `d2d775bd13a6bb468398c035435fb65b2b262bd7` |
| A02, production gateway и bounded runtime | ACCEPT / MERGED | [#17](https://github.com/kannekikent/hackatonMTSniki/pull/17) | `86be01ce2cc0267eeb4cc588d2dc12747420bac8` |
| B01, локальная платформа/Compose | ACCEPT / MERGED | [#8](https://github.com/kannekikent/hackatonMTSniki/pull/8) | `8d9a921b2a2feb5f3e79f43389d70536679ebd95` |
| B02, DB/API/UI и worker skeleton | ACCEPT / MERGED | [#14](https://github.com/kannekikent/hackatonMTSniki/pull/14) | `7e01227adc42bf90fbbe25f8571c63804cba52a5` |
| C01, схемы/fixture/benchmark specification | ACCEPT / MERGED | [#6](https://github.com/kannekikent/hackatonMTSniki/pull/6) | `0102aa9936515b39bf7d2d3046ca26e0b0383228` |
| C02, generator/Analyst template/materialize/grader | ACCEPT / MERGED | [#15](https://github.com/kannekikent/hackatonMTSniki/pull/15) | `7ec8b4c14349d39be52655ad1d82e05f3996c02c` |
| COORD-03, CI/PostgreSQL/security probes | MERGED | [#16](https://github.com/kannekikent/hackatonMTSniki/pull/16) | `4360230abd2bde3e19a215fe81b97778524fa77d` |
| COORD-02 + COORD-04, ADR/docs/согласованный CI | MERGED | [#13](https://github.com/kannekikent/hackatonMTSniki/pull/13) | `e87344e546f91bc9e71a97fe6615f52a12587f43` |

INIT/bootstrap/governance PR #4/#5 также в main. COORD-03-FINAL был промежуточным ожиданием другого порядка merge; итоговое согласование выполнено COORD-04 в #13. CI-FINAL и обновления B02/C02 обеспечили штатные pull_request проверки перед merge, отдельного product PR для них не создавалось.

Рабочие Issues A01 #1, A02 #9, B01 #2, B02 #10, C01 #3, C02 #12 теперь CLOSED/completed. A02 #9 обнаружен открытым после merge #17 и закрыт COORD-05. Дубликат C02 #11 CLOSED/not_planned, не «выполненная вторая C02». Предыдущих открытых рабочих задач первой/второй волны не осталось на этом срезе.

## Третья волна

| Задача | Issue / владелец | Плановый результат |
|---|---|---|
| A03 | [#19](https://github.com/kannekikent/hackatonMTSniki/issues/19), @lit-kostyan, OPEN/выдана | Analyst specialization и настоящий E2E к 5 декабря; зависит от A02/B03/C02 |
| B03 | [#18](https://github.com/kannekikent/hackatonMTSniki/issues/18), @flidwsws, OPEN | Найден существующий Issue/ветка b/B03-sandbox: workspace/ToolPort/Sandbox, adapter A02, C02 evidence и ранняя trusted-финализация; до local E2E |
| C03 | [#20](https://github.com/kannekikent/hackatonMTSniki/issues/20), @duckl1ngg, OPEN/выдана | Сначала handoff C02 B/A; ETL/ML baseline CPU/time split/реальные метрики — 6–8 декабря |

Недостающие A03/C03 созданы, B03 не дублировался. Новые задачи не считаются принятыми. [Матрица интерфейсов, порядок merge и required checks](docs/WAVE3_INTEGRATION.md).

## Что реализовано и что блокирует первый E2E

A02 уже предоставляет синхронный run_agent, официальный SDK ModelGateway, plan/tool/gate/ограниченный repair loop, budgets/cancel и sanitized events. В #17 разработчик сообщил 58 offline tests и реальный gateway smoke A02_OK: одна генерация, 1.219s, 22/5/27 токенов. Это его протокол приёмки, COORD-05 live smoke не повторял. Девять check-runs на main 86be01c completed/success; это автоматические проверки компонентов, не Analyst E2E.

B02 имеет migrations с разделением admin/app роли, API/UI/leases/events и canonical digest. Но entry worker CLI пока требует --fake/B02_FIXTURE_MODE, tick не финализирует ready и честно заканчивает failed. Реальных ToolPort/Sandbox/adapter/finalizer B03 ещё нет в main.

C02 materialize создаёт учебный baseline и отдельные trusted evaluation data. Независимый grader читает outputs/evidence, сам не запускает candidate. Его fixture_mode=1/execution_verified=0 допустим только в unit fixtures. Для live нужны B03 execution.json b03-sandbox-v1, primary/variant/empty и fixture_mode=0/execution_verified=1. B02 canonical hash и C02 evidence hash — разные алгоритмы; B связывает оба с одним frozen candidate. C02 template status=runnable/base_commit ещё нужно адаптировать к trusted B registry ready/base_commit_sha; существующий каталог API не доказывает готовый Analyst.

Критические зависимости: A03 + B03 safety/tools/registry/adapter + C02 real execution evidence + ранний B05 trusted gate/commit/artifacts/comment/atomic ready/human review по текущему Issue #18. Ни один snapshot/unit/health smoke не заменяет полный путь. C03 для первого Analyst не требуется, для следующих ролей обязателен. Contracts v1 и ADR-002 сохранены, LangChain/LangGraph/OpenHands не вводятся.

## Защита и демонстрационный хост

Сейчас required только contracts-and-scope (Actions app 15368), strict=true. Другие восемь checks исполняются и прошли на main, но пока НЕ required. Точная инструкция координатору по добавлению — WAVE3_INTEGRATION.md; protection/Rulesets COORD-05 не меняет, временные compatibility jobs не рекомендуются required.

Legion preflight: Win11 Home build 26200, i7-12700H/20 logical CPU, 15.7 GiB RAM, 140.5 GiB свободно на C; WSL 3.0.5, distro docker-desktop WSL2 stopped; Docker CLI 29.9.3/Compose 5.7.0 есть, daemon недоступен, Ubuntu и tunnel clients не подготовлены. Полной готовности окружения нет. GPU не требуется для первого Analyst; драйвер не проверен. [Инструкция Legion](docs/LEGION_PREP.md): до 6 GiB/6 vCPU/ориентир 50 GB, WSL preflight либо изолированная Linux VM, личные файлы/LAN/credential stores/VPN недоступны candidate, до принятого local E2E никакой публикации.

Нужны подтверждение isolation/egress, queue admission, restart/recovery, auth+HTTPS и свежий evidence bundle. Инструкции ещё не применены; VM/туннель/службы/power plan не изменялись. Резервная реальная запись ещё не предоставлена. [Приёмка и честный резерв](docs/DEMO_ACCEPTANCE.md).

## Сроки и следующий milestone

3 декабря: third-wave handoff и environment preflight; 4 декабря — целевое окно B03 ports/safety/registry; 5 декабря — настоящий локальный Analyst и принятие человеком, до этого remote gate закрыт. 6–8 — ETL/ML и остальные роли; 9 — MVP/dev benchmark; 10–11 — исправления/freeze; 11–12 — независимая оценка после freeze; 13–14 — защита. Окна задают план, не гарантируют готовность. Нет произвольного расширения бюджета из-за доступной RTX 3060 или повторного final tuning.
