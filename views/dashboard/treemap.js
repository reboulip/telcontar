import { stratify, treemap } from "d3-hierarchy";

export const MAX_DEPTH = 2; // the folders shown at once: the deeper ones are one click away
export const MAX_ROWS = 500;
export const ROOT = ".";
export const LOOSE = "./"; // the documents in no folder: no folder can have this key

const parentOf = (key) => (key.includes("/") ? key.slice(0, key.lastIndexOf("/")) : ROOT);
export const lastOf = (key) => key.split("/").at(-1);

// Where a click on a folder goes: inside it when it has folders, else inside the one that holds it.
export function inside(status, key) {
  if (key === LOOSE) return ROOT;
  return status.reliability.by_folder.some((b) => b.key.startsWith(`${key}/`)) ? key : parentOf(key);
}

// One row per folder down to MAX_DEPTH below `within`, with the documents directly in it: a bucket
// counts every document below its folder, and the documents in no folder have their own
// (kb.status, Reliability). The first row is `within`. `size` is what the area of a box follows:
// "documents" or "units".
export function folderRows(status, size = "documents", within = ROOT) {
  const { by_folder, at_root, base } = status.reliability;
  const depth = (key) => key.split("/").length;
  const deepest = MAX_DEPTH + (within === ROOT ? 0 : depth(within));
  const under = within === ROOT ? "" : `${within}/`;
  const buckets = by_folder.filter((b) => b.key.startsWith(under) && depth(b.key) <= deepest);
  const below = {};
  for (const b of buckets) below[parentOf(b.key)] = (below[parentOf(b.key)] || 0) + (b[size] || 0);
  const row = (b, parent) => ({
    key: b.key,
    parent,
    value: b.value,
    documents: b.documents,
    units: b.units || 0,
    own: Math.max(0, (b[size] || 0) - (below[b.key] || 0)),
  });
  const rows = buckets.map((b) => row(b, parentOf(b.key)));
  if (within !== ROOT) return [row(by_folder.find((b) => b.key === within), null), ...rows];
  if (at_root) rows.unshift({ ...at_root, key: LOOSE, parent: ROOT, own: at_root[size] || 0 });
  return [{ key: ROOT, parent: null, value: base, documents: status.documents.live, own: 0 }, ...rows];
}

const LETTER = 6.8; // the mean width of a letter of the map, in pixels
export const FIRST = 13; // from the top of a box to its first line
export const LINE = 15; // from one line to the next

// A name on as many lines as it needs, `most` at most: it breaks after a space, a "_", a "-" or a
// ".", and inside a word only when the word is wider than the box. It is cut only when no line is left.
export function wrap(name, width, most) {
  const room = Math.floor((width - 9) / LETTER);
  if (room < 4 || most < 1) return [];
  const lines = [""];
  for (let word of name.match(/[^\s_.-]*[\s_.-]?/g)) {
    if (lines.at(-1) && (lines.at(-1) + word.trimEnd()).length > room) lines.push("");
    for (; word.trimEnd().length > room; word = word.slice(room)) lines.splice(-1, 1, word.slice(0, room), "");
    lines[lines.length - 1] += word;
  }
  const kept = lines.map((line) => line.trim()).filter(Boolean);
  if (kept.length <= most) return kept;
  return [...kept.slice(0, most - 1), `${kept[most - 1].slice(0, room - 1)}…`];
}

const titled = (node, label) => {
  const most = Math.floor((node.y1 - node.y0 - FIRST - 4) / LINE) + 1;
  // a folder that holds others leaves them at least half of its box
  return wrap(label(node.data.key), node.x1 - node.x0, node.children ? Math.max(1, Math.floor(most / 2)) : most);
};

// The boxes of the map, with the lines of their titles: the folder shown (not the whole base), those
// below it, and the documents in no folder; null when it would not be readable.
export function layout(rows, width, height, label = lastOf) {
  if (rows.length > MAX_ROWS || rows.length < 2) return null;
  const root = stratify()
    .id((r) => r.key)
    .parentId((r) => r.parent)(rows)
    .sum((r) => r.own);
  if (!root.value) return null;
  treemap()
    .size([width, height])
    .paddingInner(3)
    .paddingOuter(3)
    // d3 places a folder before it asks for its padding: its width is known here
    .paddingTop((n) => (n.depth ? FIRST + 5 + LINE * Math.max(0, titled(n, label).length - 1) : 3))(root);
  return root
    .descendants()
    .filter((n) => n.data.key !== ROOT && n.value > 0)
    .map((n) => ({ ...n.data, x0: n.x0, y0: n.y0, x1: n.x1, y1: n.y1, lines: n.depth ? titled(n, label) : [] }));
}
