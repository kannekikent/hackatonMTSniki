# A04 — Data Engineer

Зависимость: A03-EXECUTION-FIX, PR24 bb9bbbb. Профиль ads-etl включён поверх
общего runtime, contracts v1 без изменений. Реализация не содержит ETL решения.

B05 из актуального main предоставляет pipeline ToolPort и C03 independent gate.
Обязательные полные материалы: README/schema/pipeline/normalize/public tests;
четыре raw input файла читаются только bounded samples. Runtime требует plan,
изменённый source, автоматически вызывает фиксированные pipeline/public tests,
читает CSV/metrics/report и проверяет публичные header/order/counters/SHA256.
Неуспешная команда/структурная проверка требует source repair в общем бюджете2.

Идемпотентность полного повторного запуска, shuffled/variant/empty/conflict
доказывает независимый B05/C03 gate. ToolPort B05 для публичной pipeline команды
создаёт отдельный tool output volume; два вызова этой команды НЕ доказывают
повторный запуск в одном output directory. Runtime не выдаёт такую проверку за E2E.
CSV больше32768B или общий context>65536 завершаются контролируемым отказом;
увеличение этих лимитов без отдельного решения не выполнялось.

Координатор: пересобрать worker с A04 SHA, зарегистрировать неизменённый ads-etl
штатным B05, Ultra/base URL из agent_core/README.md, max_calls30/timeout1200/
max_repairs2. Нужны настоящий model source diff, public commands, C03
primary/repeat/shuffled/variant/empty/conflict, receipt/digest, проверенный commit,
артефакты и публикация. При отсутствии независимого evidence успех не заявлять.
Live probes отложены пользователем: ключ позже предоставляет владелец аккаунта.
