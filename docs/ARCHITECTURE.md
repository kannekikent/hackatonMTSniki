# Архитектура v0.1

Срок подготовки, разработки, тестирования и защиты — 14 календарных дней, с 1 по 14 декабря 2026 года. A — Agent Core (Codex), B — Full Stack & Infrastructure (Codex), C — Data Science & Benchmark (Codex); владелец только координирует и принимает результаты. День 5 — первый сквозной агент, день 9 — интегрированный MVP и отладочный бенчмарк, дни 10–12 — исправления и независимая оценка, дни 13–14 — защита. Контракты и обязательные требования не сокращаются.

## Решение
Модульный монолит + отдельный доверенный worker + sandbox на Docker. Backend B хранит состояние, API и очередь; A реализует агентный runtime через единый Python-контракт; C предоставляет существующие учебные проекты, синтетические данные и независимые grader. Один worker для GigaChat Freemium. UI не вызывает модель напрямую. Для MVP PostgreSQL — источник истины; Redis/Kafka не требуются. База знаний — Markdown с детерминированным полнотекстовым поиском (PostgreSQL FTS или BM25), не обязательны embeddings/pgvector.

```mermaid
flowchart TD
  UI[React UI] --> API[FastAPI]
  API --> DB[(PostgreSQL: tasks, runs, events)]
  W[Trusted worker B] --> DB
  W --> CORE[Agent Core A]
  CORE --> GW[GigaChat gateway: 1 concurrent call]
  GW --> LLM[GigaChat API]
  CORE --> KB[Knowledge and repository tools]
  CORE --> SB[Sandbox: tools via trusted host]
  W --> GATE[Trusted quality gate]
  GATE --> GR[Independent grader C]
  SB --> WS[Per-run checkout and artifacts]
  GATE --> WS
  W --> GIT[Local educational Git repository]
```

## Границы
- `contracts/`: Python dataclasses and Protocols, JSON wire fields, status transitions; common v1, only coordinator changes. No DB/LLM dependencies.
- `agent_core/`: router, role prompts, provider adapter, execution/repair loop. Consumes Task, RunContext, ToolPort, EventSink, GatePort. Produces AgentOutcome. No HTTP, DB, git push, user-facing status writes. Tools do not access arbitrary host paths.
- `backend/`: REST, SQLModel/SQLAlchemy, DB migrations, task repository, worker/leases, event sink, finalization, artifact metadata. Calls A via `agent_core.entrypoint.run_agent(context, tools, emit, gate)`. B implements ports and calls trusted grader; B does not write role prompts.
- `frontend/`: task form, queue, run timeline, report, diff and metrics, human accept/reject. Uses API only, generated or typed client; no direct access to other packages.
- `infrastructure/`: Dockerfiles, local scripts, trusted sandbox controller. Host worker starts ephemeral containers via Docker CLI; no Docker socket mount in API/UI or untrusted code. Compose for API/DB/UI, worker launched on trusted host for local demo (document explicit start command). No public exposure by default.
- `data_platform/`: deterministic synthetic generator, docs, baseline repo templates and train/ETL scripts. B copies initialized baseline into separate educational Git repo. A agents modify only per-run checkout.
- `benchmark/`: development scenarios and grader interface. Private evaluation scenarios and expected outputs outside agent-visible repo/checkout (separate local or private repo controlled by C); no mount into sandbox. C owns evaluators and freezes final dataset before tuning.

## End-to-end flow
1. POST task → task queued. Worker atomically claims via transaction (`FOR UPDATE SKIP LOCKED`), creates run with unique UUID and lease, changes task to routing. Single worker lock; reject second instance for same API credential/project.
2. B initializes isolated checkout from baseline commit; run_id directory; C task metadata chooses project and allowed paths, not role (role predicted by A). Agent finds docs and repository structure, classifies into analyst/engineer/ml_engineer, records routed event. If ambiguous, fail safely; no manual hints counted as autonomous success.
3. Agent creates plan with criteria, emits plan, executes whitelisted tools. GigaChat tool calls are validated and executed by trusted host controller; outputs truncated; no raw shell on host. Tool `run_command` receives argv, cwd relative, timeout; runs inside sandbox. Network disabled by default, packages preinstalled. Read docs separate read-only source; no secrets.
4. Agent produces code and report, requests gate. B trusted gate takes candidate snapshot, validates changed paths, runs predefined mandatory tests and independent grader in separate isolated environment. Grader code/expected results never accessible to candidate process; use black-box outputs/readonly snapshots, resource caps. Feedback to agent only sanitized failure summary. No editing tests to pass. Max 2 repair attempts (3 total gate calls).
5. If gate passes, core returns outcome; B independently checks latest receipt corresponds to final candidate hash and all mandatory checks pass, artifact paths/digests, report and changed code. Commit candidate on `run/<uuid>` branch in educational repo; preserve base commit, hash, report, diff. B writes result and tracker comment atomically with status ready_for_review. If no required code diff, reject (tasks require code). No auto-merge into baseline. Human accepts/rejects only after ready.
6. If fail, timeout, provider unavailable, cancellation or worker crash → failed/cancelled; retain sanitized evidence. Expired lease marked failed, not re-executed automatically. Retry creates new task run via explicit UI action (MVP: new task clone). Orphan commit not considered accepted; reconciliation by run_id, no duplicate finalization. Cancellation checked at tool/model boundaries, during execution kill sandbox; reject ready transition after cancellation request. No claims of success based on LLM alone.

## GigaChat
Принято координатором 2 декабря 2026: официальный GigaChat SDK и собственный ограниченный последовательный runtime, один поток запросов. LangChain, LangGraph и OpenHands пока не используются; основание — реальные tool-call/continuation A01, [ADR-002](decisions/002-runtime.md). Один adapter agent_core/provider с конфигурацией role → model id; точные доступные модели получены в A01, требования организаторов к разным моделям ещё требуют подтверждения. A02 и минимальный C02 grader уже в main; настоящий Sandbox/ports/worker integration и trusted финализация B03 ещё ожидаются. Актуальные границы реализации — WAVE3_INTEGRATION.md.
- Personal credentials via env, official SDK handles OAuth/refresh; TLS verification enabled, install official CA if needed. No keys in logs, sandbox, UI, Git or prompt. No browser scraping, account pooling or token sharing. A obtains lawful own access; demo operator runs with own credentials.
- Single model call in flight, shared semaphore plus single worker; no streaming to UI required (events via DB polling). Retry transient 429/5xx/network timeout max 2, exponential jitter and Retry-After; no retries on invalid credentials/unsupported model, no fallback to paid tier. Timeouts and budgets per run: initial 30 calls, 20 min total, 60s per model call, 2 repairs, tune by pilot. Track input/output usage when provider returns it; missing usage null, not zero. Cap context and tool output (initial 8 KiB per output; preserve full log in trusted artifacts only if sanitized); no unlimited loops. Model budget exhaustion fails transparently.
- First pilot must test get_models, regular chat, structured tool call, tool-result continuation, invalid response handling, real code change, tests, latency and usage; 3 representative tasks after integration. If no permitted API or no viable tool path, stop autonomous MVP claim, raise blocker. Mock provider allowed for CI only, label demo modes clearly.

## Data and execution security
Synthetic tables users, campaigns, impressions, clicks (or impression clicked flag), RTB events, optional incoming CSV/JSON; timestamps UTC, deterministic seed. No PII. Baseline CTR classifier with time split, no target leakage. C documents schemas and acceptance. Use fresh workspace per run; no shared writeable datasets. Container non-root, read-only root FS, only candidate mount writeable, tmpfs, no network, all caps dropped, no-new-privileges, CPU/memory/PID/time bounds, no privileged mode or host namespaces; avoid following symlinks, reject path traversal/oversize output. Trusted gate enforces immutable tests outside candidate. Sandbox is risk reduction, not production isolation. Do not expose demo publicly. Treat docs and generated code as untrusted; never execute agent instructions on host. No logs with secrets.

## MVP exclusions
No production deployment, billing, multi-user auth unless needed for local demo, Kafka cluster, custom vector database, concurrent agents, cross-agent handoffs, fancy animation. Three agents may execute sequentially, but each must solve its own task type. Mandatory features cannot be omitted.
