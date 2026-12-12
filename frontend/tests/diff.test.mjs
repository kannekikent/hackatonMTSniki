import assert from "node:assert/strict";
import { test } from "node:test";
import { diffChunks } from "../src/diff.ts";

test("separates git metadata from changed lines and preserves the exact text", () => {
  const input = [
    "diff --git a/x b/x\r\n",
    "index 123..456\n",
    "--- a/x\n",
    "+++ b/x\n",
    "@@ -1 +1,2 @@\n",
    "--- removed text\n",
    "+++ added text\n",
    "+<b>literal</b>\n",
    "diff --git a/y b/y\n",
    "GIT binary patch\n",
    "+encoded data",
  ].join("");
  const chunks = diffChunks(input);
  assert.equal(chunks.map(chunk => chunk.text).join(""), input);
  assert.deepEqual(chunks.filter(chunk => ["removed", "added"].includes(chunk.kind)), [
    { kind: "removed", text: "--- removed text\n" },
    { kind: "added", text: "+++ added text\n+<b>literal</b>\n" },
  ]);
  assert.deepEqual(diffChunks(""), []);
});
