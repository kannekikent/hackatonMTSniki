import assert from "node:assert/strict";
import { test } from "node:test";
import { fetchHealth } from "../src/health.ts";

const cases = [
  ["available backend and database", 200, '{"status":"ok"}', "online"],
  ["database unavailable", 503, '{"code":"database_unavailable"}', "database-unavailable"],
  ["proxy error", 502, "Bad Gateway", "offline"],
  ["malformed health response", 200, "<html></html>", "offline"],
  ["unexpected health response", 200, '{"status":"unexpected"}', "offline"],
];

for (const [description, status, body, expected] of cases) {
  test(description, async (t) => {
    const fetch = t.mock.method(globalThis, "fetch", async () => new Response(body, { status }));

    assert.equal(await fetchHealth(new AbortController().signal), expected);
    assert.equal(fetch.mock.calls[0].arguments[0], "/health");
    assert.equal(fetch.mock.calls[0].arguments[1].cache, "no-store");
  });
}

test("unreachable backend", async (t) => {
  t.mock.method(globalThis, "fetch", async () => {
    throw new TypeError("fetch failed");
  });

  assert.equal(await fetchHealth(new AbortController().signal), "offline");
});
