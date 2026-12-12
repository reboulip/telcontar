// A folder tree from base-relative paths. Rows are depth first, folders before files.
export function rowsOf(paths) {
  const root = new Map();
  for (const path of paths) {
    let node = root;
    const parts = path.split("/");
    parts.forEach((name, index) => {
      if (!node.has(name)) node.set(name, index === parts.length - 1 ? null : new Map());
      node = node.get(name) ?? new Map();
    });
  }
  const rows = [];
  const walk = (node, prefix, depth) => {
    const entries = [...node].sort(
      (a, b) => Number(!a[1]) - Number(!b[1]) || a[0].localeCompare(b[0]),
    );
    for (const [name, child] of entries) {
      const path = prefix ? `${prefix}/${name}` : name;
      rows.push({ path, name, depth, dir: child !== null });
      if (child) walk(child, path, depth + 1);
    }
  };
  walk(root, "", 0);
  return rows;
}
