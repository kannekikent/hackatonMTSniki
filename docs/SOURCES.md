# Источники и переиспользование
Проверка документации 28.11.2026. Сами библиотеки в этом комплекте не запускались.

- https://developers.sber.ru/docs/ru/gigachat/individuals-quickstart — регистрация физлица и получение доступа.
- https://developers.sber.ru/docs/ru/gigachat/limitations — один поток для физлиц. Использовать один доверенный worker, очередь, не обходить лимиты множеством аккаунтов.
- https://developers.sber.ru/docs/ru/gigachat/tariffs/commercial — Freemium для личного некоммерческого использования. Координатор уточняет условия хакатона и допустимость командного демо. Если нельзя, запросить разрешённый доступ; не автоматизировать браузерный чат.
- https://github.com/ai-forever/gigachat — официальный Python SDK, credentials/scope, получение списка моделей.
- https://github.com/ai-forever/langchain-gigachat — LangChain-интеграция, bind_tools; основной кандидат вместе с https://github.com/langchain-ai/langgraph.
- https://github.com/OpenHands/software-agent-sdk и https://github.com/ai-forever/gpt2giga — альтернативный runtime через адаптер; использовать только если пилот подтверждает tool calls, корректность контекста и изоляцию.
- https://github.com/fastapi/full-stack-fastapi-template — B адаптирует React/FastAPI/PostgreSQL/Docker. Импортировать только в разрешённые директории, не поверх корня; не переносить лишние функции без необходимости.
- https://github.com/langchain-ai/open-swe — образец рабочего цикла, не зависимость.
- https://github.com/microsoft/RD-Agent — образец ML-итераций, не зависимость.
- https://github.com/openai/mle-bench и https://github.com/snap-stanford/MLAgentBench — образцы независимой оценки, не зависимости.

Для всех заимствований зафиксировать commit/tag, лицензию, URL, что скопировано, изменения; сохранить NOTICE/LICENSE. Проверить правила соревнования. Не использовать непроверенные alpha-версии по умолчанию. A/B/C фиксируют точные версии после smoke test, каждый в своём lockfile. Выбор базового runtime фиксируется ADR-002, пока статус pending.
