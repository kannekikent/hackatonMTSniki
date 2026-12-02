# ADR-002 — официальный SDK и последовательный runtime

Статус: ACCEPTED координатором, 2 декабря 2026 (COORD-02). Контракты v1 сохранены.

Используем официальный GigaChat SDK и собственный ограниченный последовательный агентный runtime. Один поток запросов: один активный worker и сериализация в ModelGateway. LangChain, LangGraph и OpenHands пока не используются. Это заменяет предварительный выбор архитектуры v0.1; повторное сравнение фреймворков для A02 не требуется.

Основание: принятый A01, [PR #7](https://github.com/kannekikent/hackatonMTSniki/pull/7), merge `d2d775bd13a6bb468398c035435fb65b2b262bd7`. В agent_core/spikes/live-results.json зафиксированы реальные tool-call и continuation на модели GigaChat, SDK gigachat==0.2.4: результат функции возвращён модели, проверено missing=2. Реальный прогон выполнен разработчиком; COORD-02 его повторно не запускал.

Границы доказательства: spike разбирал сгенерированный Python через AST, не исполнял его; это не рабочий Data Analyst и не доказательство Sandbox/gate. Не измерены tokens и транспортные HTTP requests, намеренно не проверены live timeout/auth/concurrency. Условия API и разрешение организаторов проверяются отдельно; ответ API не доказывает соответствие правилам хакатона.

Целевая реализация: A02 предоставляет synchronous run_agent(context,tools,emit,gate), лимиты RunContext, timeouts, cancellation и ограниченные retry. B03 выполняет недоверенный код только через Docker Sandbox доверенного контроллера; никаких candidate import/exec на хосте. C02 предоставляет минимальный независимый Analyst grader, B связывает доверенный receipt с итоговым digest и проверяет артефакты перед ready. Самооценка модели не является приёмкой.

На момент решения в main есть только A01 spike, B01 платформа и C01 спецификации/fixture. Runtime A02, Sandbox B03, независимый grader C02 и финализация B ещё не реализованы. Расширение grader для всех ролей и final benchmark остаются C04.
