function fenceFor(text) {
  const runs = String(text).match(/`+/g) || [];
  const longest = runs.reduce((max, run) => Math.max(max, run.length), 2);
  return "`".repeat(longest + 1);
}

export function formatComment(entry) {
  const device = entry.device ? ` — ${entry.device}` : "";
  const heading = `### #${entry.id} ${entry.selector || entry.path || entry.tag || "element"}${device}`;
  const lines = [heading];
  lines.push(`Comment: ${entry.comment}`);
  const meta = [];
  if (entry.page) meta.push(`page: ${entry.page}`);
  if (entry.url) meta.push(`url: ${entry.url}`);
  if (entry.path) meta.push(`path: ${entry.path}`);
  if (entry.text) meta.push(`text: "${entry.text}"`);
  if (entry.capturedAt) meta.push(`captured: ${entry.capturedAt}`);
  if (meta.length) lines.push(meta.join(" | "));
  const json = JSON.stringify(entry, null, 2);
  const fence = fenceFor(json);
  lines.push(`${fence}json`, json, fence);
  return lines.join("\n");
}

export function formatMarkdown(entries) {
  if (!entries || !entries.length) return "No UI comments.";
  return ["UI comments attached from the element inspector:", ...entries.map(formatComment)].join("\n\n");
}
