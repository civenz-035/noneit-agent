import test from "node:test";
import assert from "node:assert/strict";
import deepLink from "../src/lib/deep-link.js";

const { parseDeepLink, findDeepLink, PROTOCOL } = deepLink;

test("session deep links parse from path and query forms", () => {
  assert.deepEqual(parseDeepLink("noneit-agent://session/abc-123"), { action: "session", sessionId: "abc-123" });
  assert.deepEqual(parseDeepLink("noneit-agent://open?session=abc-123"), { action: "session", sessionId: "abc-123" });
  assert.deepEqual(parseDeepLink("noneit-agent://session/abc%20d"), { action: "session", sessionId: "abc d" });
});

test("open and new actions parse, anything else is rejected", () => {
  assert.deepEqual(parseDeepLink(`${PROTOCOL}://new`), { action: "new" });
  assert.deepEqual(parseDeepLink(`${PROTOCOL}://open`), { action: "open" });
  assert.equal(parseDeepLink("https://evil.example/session/abc"), null);
  assert.equal(parseDeepLink("noneit-agent://teleport/x"), null);
  assert.equal(parseDeepLink("not a url"), null);
  assert.equal(parseDeepLink(undefined), null);
});

test("findDeepLink scans process argv and ignores flags", () => {
  assert.deepEqual(findDeepLink(["/usr/bin/electron", ".", "--flag", "noneit-agent://session/xyz"]), {
    action: "session",
    sessionId: "xyz",
  });
  assert.equal(findDeepLink(["electron", "."]), null);
});
