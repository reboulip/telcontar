import { stratify, treemap } from "d3-hierarchy";

export const MAX_DEPTH = 3;
export const MAX_ROWS = 500;
const ROOT = ".";
export const LOOSE = "./"; // the documents in no folder: no folder can have this key

// One row per folder down to MAX_DEPTH, with the documents directly in it: a bucket counts every
// document below its folder, and the documents in no folder have their own (kb.status, Reliability).
// `size` is what the area of a box follows: "documents" or "units".
export function folderRows(status, size = "documents") {
  const buckets = status.reliability.by_folder.filter(
    (b) => b.key && b.key.split("/").length <= MAX_DEPTH,
  );
  const parentOf = (key) => (key.includes("/") ? key.slice(0, key.lastIndexOf("/")) : ROOT);
  const below = {};
  for (const b of buckets) below[parentOf(b.key)] = (below[parentOf(b.key)] || 0) + (b[size] || 0);
  const rows = buckets.map((b) => ({
    key: b.key,
    parent: parentOf(b.key),
    value: b.value,
    documents: b.documents,
    units: b.units || 0,
    own: Math.max(0, (b[size] || 0) - (below[b.key] || 0)),
  }));
  const top = { key: ROOT, parent: null, value: status.reliability.base, documents: status.documents.live };
  const loose = status.reliability.at_root;
  if (loose) rows.unshift({ ...loose, key: LOOSE, parent: ROOT, own: loose[size] || 0 });
  return [{ ...top, own: 0 }, ...rows];
}

// The boxes of the map, one per folder below the root and one for the documents in no folder; null when it would not be readable.
export function layout(rows, width, height) {
  if (rows.length > MAX_ROWS || rows.length < 2) return null;
  const root = stratify()
    .id((r) => r.key)
    .parentId((r) => r.parent)(rows)
    .sum((r) => r.own);
  if (!root.value) return null;
  treemap().size([width, height]).paddingInner(3).paddingOuter(3).paddingTop(18)(root);
  return root.descendants().filter((n) => n.depth > 0 && n.value > 0).map((n) => ({ ...n.data, x0: n.x0, y0: n.y0, x1: n.x1, y1: n.y1 }));
}
