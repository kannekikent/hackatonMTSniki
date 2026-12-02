import assert from "node:assert/strict";
import { test } from "node:test";
import { api } from "../src/api.ts";

test("creates tasks through the same-origin v1 API using only request fields", async t => {
  const body = { title: "Test", description: "Smoke fixture", project_id: "b02-smoke" };
  const fetcher = t.mock.method(globalThis, "fetch", async () =>
    new Response(JSON.stringify({ task_id: "time-tested" }), { status: 201 }));
  assert.equal((await api.create(body)).task_id, "time-tested");
  const [url, options] = fetcher.mock.calls[0].arguments;
  assert.equal(url, "/api/v1/tasks");
  assert.equal(options.method, "POST");
  assert.deepEqual(JSON.parse(options.body), body);
});

test("passes the event cursor and preserves the server's next cursor", async t => {
  const fetcher = t.mock.method(globalThis, "fetch", async () =>
    new Response(JSON.stringify({ items: [], next_after: 7 }), { status: 200 }));
  assert.equal((await api.events("some/run", 7)).next_after, 7);
  assert.equal(fetcher.mock.calls[0].arguments[0], "/api/v1/runs/some%2Frun/events?after=7");
});

test("uses a backend error message without displaying the response object", async t => {
  t.mock.method(globalThis, "fetch", async () =>
    new Response(JSON.stringify({ code: "project_unavailable", message: "Project is unavailable." }), { status: 409 }));
  await assert.rejects(api.projects(), { message: "Project is unavailable." });
});
