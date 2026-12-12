import type { Run, RunEvent, TaskStatus } from "./api";

export const statusLabels: Record<TaskStatus, string> = {
  queued: "В очереди",
  routing: "Назначение специалиста",
  running: "Выполнение",
  validating: "Независимая проверка",
  ready_for_review: "Ожидает решения",
  accepted: "Принята",
  rejected: "Отклонена",
  failed: "Ошибка выполнения",
  cancelled: "Отменена",
};

export const roleLabels = {
  analyst: "Аналитик данных",
  engineer: "Инженер данных",
  ml_engineer: "ML-инженер",
};

export const activeStatuses = new Set<TaskStatus>(["queued", "routing", "running", "validating"]);
export const publishedStatuses = new Set<TaskStatus>(["ready_for_review", "accepted", "rejected"]);

const eventLabels = new Map([
  ["routed", "Специализация назначена"],
  ["plan", "План работы подготовлен"],
  ["tool_started", "Запущен инструмент"],
  ["tool_finished", "Вызов инструмента завершён"],
  ["model_usage", "Выполнен запрос к модели"],
  ["gate", "Событие независимой проверки"],
  ["repair", "Запрошено исправление"],
  ["error", "Выполнение прервано"],
  ["artifact", "Опубликован артефакт"],
]);

const toolNames = new Set(["search_docs", "list_files", "read_file", "write_file", "run_command"]);

const routingReasons = new Map([
  ["within_scope", "Задача соответствует специализации"],
  ["project_mismatch", "Специализация не соответствует выбранному проекту"],
  ["out_of_scope", "Задача вне поддерживаемой области"],
  ["ambiguous", "Для выбора специализации нужно уточнить задание"],
  ["invalid", "Не удалось классифицировать задачу"],
]);

const errorLabels = new Map([
  ["gate_failed", "Независимая проверка не пройдена. Посмотрите журнал запуска."],
  ["gate_unavailable", "Независимая проверка недоступна. Сообщите оператору."],
  ["lease_expired", "Исполнитель потерял связь с платформой. Сообщите оператору."],
  ["timeout", "Время выполнения истекло. Посмотрите последний этап в журнале."],
  ["baseline_unavailable", "Рабочая копия проекта недоступна. Сообщите оператору."],
  ["project_unavailable", "Проект недоступен. Обновите список проектов."],
  ["project_not_found", "Проект больше не доступен. Обновите список проектов."],
  ["database_unavailable", "Хранилище недоступно. Повторите запрос позже."],
  ["invalid_transition", "Статус задачи изменился. Обновите сведения о задаче."],
]);

export function isFinalProject(projectId: string): boolean {
  return projectId.startsWith("final-");
}

function routingData(event: RunEvent): Record<string, unknown> | null {
  const data = event.data.routing;
  return event.kind === "status" && typeof data === "object" && data !== null && !Array.isArray(data)
    ? data as Record<string, unknown> : null;
}

export function assignmentReason(events: RunEvent[], role: Run["role"]): string | undefined {
  if (!role) return;
  const decision = events.map(routingData).filter(data => data !== null).at(-1);
  if (decision?.selected_role === role && decision.supported === true && decision.refusal_category == null
      && decision.reason_category === "within_scope") {
    return routingReasons.get("within_scope");
  }
}

export function eventLabel(event: RunEvent): string {
  const fallback = eventLabels.get(event.kind) ?? "Обновление запуска";
  if (event.kind === "status") {
    const status = event.data.status;
    if (status === "validating") return "Начата независимая проверка";
    if (typeof status === "string" && Object.hasOwn(statusLabels, status)) {
      return statusLabels[status as TaskStatus];
    }
    const routing = routingData(event);
    const reason = routing?.reason_category;
    if (reason === "within_scope" && (routing?.supported !== true || routing.refusal_category != null)) {
      return "Классификация не подтвердила специализацию";
    }
    const label = typeof reason === "string" ? routingReasons.get(reason) : undefined;
    if (label) return "Классификация · " + label;
  }
  if (event.kind === "tool_started" || event.kind === "tool_finished") {
    const name = event.data.name;
    const label = event.kind === "tool_finished" && event.data.ok === false ? "Вызов инструмента завершился ошибкой" : fallback;
    return typeof name === "string" && toolNames.has(name) ? label + " · " + name : label;
  }
  if (event.kind === "gate" && typeof event.data.passed === "boolean") {
    return event.data.passed ? "Независимая проверка пройдена" : "Независимая проверка не пройдена";
  }
  return fallback;
}

export function runError(code: string | null | undefined): string {
  return errorLabels.get(code ?? "") ?? "Не удалось завершить запуск. Посмотрите журнал запуска.";
}

export function requestError(error: unknown, fallback: string): string {
  const code = error instanceof Error && "code" in error ? error.code : null;
  return typeof code === "string" ? errorLabels.get(code) ?? fallback : fallback;
}

export function durationLabel(start: string, end: string | null, now: number | null): string | null {
  const startTime = Date.parse(start);
  const endTime = end ? Date.parse(end) : now;
  if (endTime === null || !Number.isFinite(endTime) || !Number.isFinite(startTime) || endTime < startTime) {
    return null;
  }
  const seconds = Math.floor((endTime - startTime) / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  const remainder = seconds % 60;
  return [hours && hours + " ч", (hours || minutes) ? minutes + " мин" : "", remainder + " с"]
    .filter(Boolean).join(" ");
}

const clock = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function eventTime(at: string): string {
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? "—" : clock.format(date);
}
