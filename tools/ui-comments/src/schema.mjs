// Context schema shared with the in-app inspector payload (web/js/inspector.js).
export const SOURCE = "ui-comments";

const str = (value, max) => String(value == null ? "" : value).trim().slice(0, max);
const num = (value) => {
  const n = Number(value);
  return Number.isFinite(n) ? Math.round(n * 100) / 100 : 0;
};

function rect(value) {
  if (!value || typeof value !== "object") return null;
  return {
    x: num(value.x),
    y: num(value.y),
    width: num(value.width),
    height: num(value.height),
  };
}

function styles(value) {
  if (!value || typeof value !== "object") return null;
  return {
    color: str(value.color, 40),
    backgroundColor: str(value.backgroundColor, 40),
    fontSize: str(value.fontSize, 20),
    fontFamily: str(value.fontFamily, 80),
    padding: str(value.padding, 80),
  };
}

function accessibility(value) {
  if (!value || typeof value !== "object") return null;
  return {
    name: str(value.name, 120),
    role: str(value.role, 40),
    keyboardFocusable: Boolean(value.keyboardFocusable),
  };
}

export function normalizeContext(raw) {
  if (!raw || typeof raw !== "object") return null;
  const comment = str(raw.comment, 4000);
  const selector = str(raw.selector, 300);
  if (!comment) return null;
  if (!selector && !str(raw.path, 600)) return null;
  return {
    source: str(raw.source, 40) || SOURCE,
    page: str(raw.page, 500),
    url: str(raw.url, 2000),
    device: str(raw.device, 80),
    selector,
    path: str(raw.path, 600),
    tag: str(raw.tag, 40),
    elementId: str(raw.id, 200),
    classes: Array.isArray(raw.classes) ? raw.classes.slice(0, 20).map((c) => str(c, 120)) : [],
    text: str(raw.text, 200),
    rect: rect(raw.rect),
    styles: styles(raw.styles),
    accessibility: accessibility(raw.accessibility),
    comment,
    capturedAt: str(raw.capturedAt, 40) || new Date().toISOString(),
  };
}
