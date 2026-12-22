import { stratify, treemap } from "d3-hierarchy";

export const MAX_DEPTH = 3;
export const MAX_ROWS = 500;
const ROOT = ".";

// One row per folder down to MAX_DEPTH, with the documents directly in it: a bucket counts every
// document below its folder, and the root has no bucket (kb.status, Reliability).
export function folderRows(status) {
  const buckets = status.reliability.by_folder.filter(
    (b) => b.key && b.key.split("/").length <= MAX_DEPTH,
  );
  const parentOf = (key) => (key.includes("/") ? key.slice(0, key.lastIndexOf("/")) : ROOT);
  const below = {};
  for (const b of buckets) below[parentOf(b.key)] = (below[parentOf(b.key)] || 0) + b.documents;
  const rows = buckets.map((b) => ({
    key: b.key,
    parent: parentOf(b.key),
    value: b.value,
    documents: b.documents,
    own: Math.max(0, b.documents - (below[b.key] || 0)),
  }));
  const top = { key: ROOT, parent: null, value: status.reliability.base, documents: status.documents.live };
  return [{ ...top, own: Math.max(0, top.documents - (below[ROOT] || 0)) }, ...rows];
}

// The boxes of the map, one per folder below the root; null when it would not be readable.
export function layout(rows, width, height) {
  if (rows.length > MAX_ROWS || rows.length < 2) return null;
  const root = stratify()
    .id((r) => r.key)
    .parentId((r) => r.parent)(rows)
    // the documents beside the folders have no box: without this they leave a hole
    .sum((r) => (r.parent === null ? 0 : r.own));
  if (!root.value) return null;
  treemap().size([width, height]).paddingInner(3).paddingOuter(3).paddingTop(18)(root);
  return root.descendants().filter((n) => n.depth > 0).map((n) => ({ ...n.data, x0: n.x0, y0: n.y0, x1: n.x1, y1: n.y1 }));
}
