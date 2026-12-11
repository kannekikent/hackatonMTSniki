import assert from "node:assert/strict";
import { test } from "node:test";
import { ApiError } from "../src/api.ts";
import { durationLabel, eventLabel, isFinalProject, requestError, runError } from "../src/demo.ts";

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
  assert.equal(eventLabel(event), "Независимая проверка");
  assert.equal(eventLabel({ ...event, data: { status: "constructor" } }), "Обновление запуска");
  assert.match(runError("gate_failed"), /Независимая проверка не пройдена/);
  assert.doesNotMatch(runError("private error"), /private error/);
  assert.equal(requestError(new Error("private response"), "fallback"), "fallback");
  assert.match(requestError(new ApiError("raw", "database_unavailable"), "fallback"), /Хранилище недоступно/);
});
