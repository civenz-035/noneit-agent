import test from "node:test";
import assert from "node:assert/strict";
import { normalizeContext } from "../src/schema.mjs";

test("normalizeContext requires comment and selector", () => {
  assert.equal(normalizeContext({}), null);
  assert.equal(normalizeContext({ selector: "#a" }), null);
  assert.equal(normalizeContext({ comment: "hi" }), null);
});

test("normalizeContext keeps the inspector payload shape", () => {
  const out = normalizeContext({
    page: "Demo",
    url: "http://localhost:3000/",
    device: "390x844",
    selector: "button.cta",
    path: "body > button.cta",
    tag: "button",
    id: "",
    classes: ["cta", "primary"],
    text: "Buy now",
    rect: { x: 10.1234, y: 20, width: 100, height: 40 },
    styles: { color: "rgb(255, 255, 255)", backgroundColor: "rgb(37, 99, 235)", fontSize: "14px", fontFamily: "Inter", padding: "8px" },
    accessibility: { name: "Buy now", role: "button", keyboardFocusable: true },
    comment: "  make this green  ",
  });
  assert.equal(out.source, "ui-comments");
  assert.equal(out.comment, "make this green");
  assert.equal(out.selector, "button.cta");
  assert.equal(out.rect.x, 10.12);
  assert.equal(out.accessibility.keyboardFocusable, true);
  assert.ok(out.capturedAt);
});
