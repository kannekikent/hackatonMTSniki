# Приёмка настоящей демонстрации и резерв

Цель — локальный Analyst 5 декабря 2026, затем три роли и защита 13–14 декабря. Это будущий сценарий: COORD-05 не проводил live E2E. Ведущий — координатор, A — агент/SDK, B — платформа/Sandbox/финализация, C — данные/grader. Пререквизиты — [WAVE3_INTEGRATION.md](WAVE3_INTEGRATION.md) и [LEGION_PREP.md](LEGION_PREP.md).

## До демонстрации

- Зафиксировать main/baseline/image SHA, model ID/SDK/locks, seed и dataset/evaluator hashes, версии grader и оба digest formats. Секреты не входят в пакет evidence.
- На чистом учебном repo подтвердить реальные Sandbox isolation/negative tests B03; candidate не видит platform, grader, Windows/home mounts, LAN, key stores/VPN/socket. Нет host execution candidate.
- Мигратор completed/0, API/UI/PostgreSQL healthy; trusted registry содержит реальный ads-analytics/base_commit_sha. B02_FIXTURE_MODE выключен; fake worker/fixture evidence запрещены для live.
- Оператор имеет законные credentials/CA, TLS проверяется; выбран реально доступный GigaChat model. Лимиты RunContext и deadline зафиксированы, один provider request одновременно. Административные и app DB secrets разделены.
- Принят локальный queue limit: один active, максимум один queued. Если API admission cap ещё не реализован B, только операторский localhost-запуск; remote gate закрыт.
- Есть очищенная запись ранее успешного полного запуска, статический evidence bundle и сценарий восстановления. Если записи пока нет, резерв «не подготовлен», не придумывать её.

## Живой прогон: PASS только целиком

| № | В браузере / системе | Ответственный | Сохраняемое доказательство |
|---|---|---|---|
| 1 | Создать dev-задачу по пропускам/CTR в существующем ads-analytics через форму | B + ведущий | UUID, title/description, project/base SHA, queued; роль не вводится заранее |
| 2 | Worker получает ровно один claim и выбирает Analyst | B/A | lease, routing/routed/plan events, правильная роль из описания |
| 3 | Модель вызывает инструменты и получает continuation | A | Реальный GigaChat, model id, sanitized attempts/usage; неизвестные токены=null, никаких credentials в UI |
| 4 | Агент читает разрешённые документы и меняет src | A/B | Tool events и настоящий кодовый diff, data/tests/protected files не менялись |
| 5 | Программа запускается в Sandbox и выполняется на контролируемых входах | B/C | Image SHA, argv, exit codes, resource/time/cancel bounds; outputs primary/variant/empty; сведения об изоляции |
| 6 | Trusted C02 grader пересчитывает результат вне процесса кандидата | C/B | JSON passed/checks/metrics, CLI exit, mandatory checks, fixture_mode=0 и execution_verified=1; frozen evidence/hash binding |
| 7 | Доверенный worker перепроверяет финальный snapshot и фиксирует результат | B | Canonical digest GateReceipt, receipt_id, verified code commit, base SHA, diff, report/artifact hashes; нет изменений после gate |
| 8 | UI показывает report/metrics/checks/code/comment и ready_for_review | B/A | Sanitized report с методом/выводами/ограничениями, реальный comment; state transition атомарен |
| 9 | Человек нажимает accept/reject с комментарием | Ведущий/B | accepted/rejected только из ready; baseline не сливается автоматически |

Требуется исходно осмысленный baseline, а не пустой каталог. Сохранить UTC/elapsed/queue time, run_id, все исходы, provider attempts и вмешательства. Прогон с ручной починкой candidate, fake model или fixture grader не считается автономным успехом.

## Обязательные отрицательные случаи до допуска

Failed grader, empty checks, stale snapshot/digest, forbidden file edit, missing report/no code diff, duplicate finalization, cancelled/expired lease и provider timeout/auth error не дают ready. Попытки выхода за allowed paths, доступа к Windows/LAN/secrets/socket, запуска host shell, fork/resource bomb и network access в Sandbox должны отвергаться с доказательством B. Проверять безопасными ограниченными fixtures, не разрушительным кодом. UI не исполняет HTML/JS отчёта. Если хотя бы одна критическая граница не подтверждена — остановка live и remote publication.

## Резерв при отсутствии интернета / GigaChat

1. Чётко объявить: «Резервная запись фактического запуска от <дата>, версия <SHA>, не живой вызов GigaChat». Показать её отдельным источником, не выдавать воспроизведение видео за новый run.
2. Открыть локальные статические артефакты сохранённого run: task → events → code diff/commit → Sandbox evidence → grader/receipt → report → human review. Не зависеть от туннеля или внешнего CDN.
3. Если нужно показать интерфейс вживую, маркировать «offline просмотр сохранённых результатов». Синтетическая B02 fixture — отдельная демонстрация API/очереди с fake mode, она завершает failed и не заменяет E2E.
4. Если настоящей успешной записи нет, показать только реализованные компоненты и честный blocker. Не запускать бесконечные retries, не менять тариф/модель и не ставить ready вручную.
5. После восстановления интернета новый run имеет новый ID, а старый failed/timeout сохраняется. Не исправлять журнал задним числом.

Публикационный gate: координатор принимает evidence локального E2E, B подтверждает auth на UI и API (анонимный/неразрешённый пользователь отвергается), capacity/cancel/recovery и отсутствие обхода origin, затем отдельно включает выбранный защищённый доступ. Туннель и резервная запись пока не созданы.
