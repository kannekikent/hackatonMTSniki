import assert from "node:assert/strict";
import { test } from "node:test";
import { ApiError } from "../src/api.ts";
import { assignmentReason, durationLabel, eventLabel, isFinalProject, requestError, runError } from "../src/demo.ts";

test("uses recorded run timestamps and freezes elapsed time after finish", () => {
  const started = "2026-12-11T09:00:00Z";
  const finished = "2026-12-11T10:01:02Z";
  assert.equal(durationLabel(started, finished, Date.parse("2026-12-11T12:00:00Z")), "1 ч 1 мин 2 с");
  assert.equal(durationLabel(started, null, Date.parse("2026-12-11T09:00:09Z")), "9 с");
  assert.equal(durationLabel(started, null, null), null);
  assert.equal(durationLabel(finished, started, null), null);
  assert.equal(durationLabel("invalid", finished, null), null);
});

test("groups actual final project identifiers", () => {
  assert.equal(isFinalProject("final-etl-001"), true);
  assert.equal(isFinalProject("ads-etl"), false);
});

test("uses fixed public status and error labels without exposing messages", () => {
  const event = { kind: "status", message: "private details", data: { status: "validating" } };
  assert.equal(eventLabel(event), "Начата независимая проверка");
  assert.equal(eventLabel({ ...event, data: { status: "constructor" } }), "Обновление запуска");
  assert.match(runError("gate_failed"), /Независимая проверка не пройдена/);
  assert.doesNotMatch(runError("private error"), /private error/);
  assert.equal(requestError(new Error("private response"), "fallback"), "fallback");
  assert.match(requestError(new ApiError("raw", "database_unavailable"), "fallback"), /Хранилище недоступно/);
});

test("uses tool names and boolean outcomes from the public event only", () => {
  const started = { kind: "tool_started", data: { name: "read_file" } };
  const failed = { kind: "tool_finished", data: { name: "run_command", ok: false } };
  assert.equal(eventLabel(started), "Запущен инструмент · read_file");
  assert.equal(eventLabel(failed), "Вызов инструмента завершился ошибкой · run_command");
  assert.equal(eventLabel({ ...failed, data: { name: "private token", ok: "false" } }),
    "Вызов инструмента завершён");
});

test("distinguishes actual gate outcomes and repair requests without inference", () => {
  assert.equal(eventLabel({ kind: "gate", data: { passed: false } }), "Независимая проверка не пройдена");
  assert.equal(eventLabel({ kind: "gate", data: { passed: true } }), "Независимая проверка пройдена");
  assert.equal(eventLabel({ kind: "gate", data: { passed: "true" } }), "Событие независимой проверки");
  assert.equal(eventLabel({ kind: "repair", data: {} }), "Запрошено исправление");
  assert.equal(eventLabel({ kind: "status", data: { status: "running" } }), "Выполнение");
});

test("shows assignment reason only when a public routing decision matches the confirmed role", () => {
  const decision = {
    kind: "status",
    data: { routing: { selected_role: "analyst", supported: true, reason_category: "within_scope", refusal_category: null } },
  };
  const refused = { ...decision, data: { routing: { ...decision.data.routing, refusal_category: "routing_contradiction" } } };
  assert.equal(assignmentReason([decision], "analyst"), "Задача соответствует специализации");
  assert.equal(assignmentReason([decision], "engineer"), undefined);
  assert.equal(assignmentReason([decision], null), undefined);
  assert.equal(assignmentReason([decision, refused], "analyst"), undefined);
  assert.equal(assignmentReason([{ kind: "routed", data: { role: "analyst" } }], "analyst"), undefined);
  assert.equal(eventLabel(refused), "Классификация не подтвердила специализацию");
  assert.equal(eventLabel({ kind: "status", data: { routing: { reason_category: "secret" } } }), "Обновление запуска");
});
