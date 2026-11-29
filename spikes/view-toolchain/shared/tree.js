// Pure tree helpers shared by both variants. Nodes: { name, type: "dir"|"file", children? }.
// Paths exclude the root name; the root is "".

export function flatten(node, prefix = "", depth = 0) {
  const rows = [];
  if (depth === 0) rows.push({ path: "", name: node.name, type: "dir", depth });
  for (const child of node.children || []) {
    const path = prefix ? `${prefix}/${child.name}` : child.name;
    rows.push({ path, name: child.name, type: child.type, depth: depth + 1 });
    if (child.type === "dir") rows.push(...flatten(child, path, depth + 1));
  }
  return rows;
}

// Return a new tree with the file at `from` moved into folder `toDir`, or null if refused
// (not a file, unknown target, same folder, or name collision: never overwrite).
export function moveFile(tree, from, toDir) {
  const copy = JSON.parse(JSON.stringify(tree));
  const find = (path) =>
    path
      .split("/")
      .filter(Boolean)
      .reduce((node, part) => node && (node.children || []).find((c) => c.name === part), copy);
  const parts = from.split("/");
  const name = parts.pop();
  const source = find(parts.join("/"));
  const target = find(toDir);
  const file = source && source.children.find((c) => c.name === name);
  if (!file || file.type !== "file" || !target || target.type !== "dir") return null;
  if (target === source || target.children.some((c) => c.name === name)) return null;
  source.children.splice(source.children.indexOf(file), 1);
  target.children.push(file);
  return copy;
}
