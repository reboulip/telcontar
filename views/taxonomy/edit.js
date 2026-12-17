// Changes of a flat list of categories linked by `parent`.
export function descendants(categories, id) {
  const found = new Set([id]);
  for (let grew = true; grew;) {
    grew = false;
    for (const c of categories)
      if (found.has(c.parent) && !found.has(c.id)) grew = Boolean(found.add(c.id));
  }
  return found;
}

// A category goes under another, never under itself or its own children, nor too deep.
export function moveUnder(categories, id, parent, maxDepth = Infinity) {
  if (!categories.some((c) => c.id === id) || descendants(categories, id).has(parent))
    return categories;
  if (!fits(categories, id, parent, maxDepth)) return categories; // the save would refuse it
  return categories.map((c) => (c.id === id ? { ...c, parent: parent || null } : c));
}

export function newId(categories, name) {
  const plain = name.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
  let slug = plain
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 56);
  if (!/^[a-z]/.test(slug)) slug = `c_${slug}`;
  const taken = new Set(categories.map((c) => c.id));
  let id = slug;
  for (let n = 2; taken.has(id); n++) id = `${slug}_${n}`;
  return id;
}

export function treeOf(categories) {
  const rows = [];
  const walk = (parent, depth) => {
    for (const category of categories.filter((c) => (c.parent || null) === parent)) {
      rows.push({ category, depth });
      walk(category.id, depth + 1);
    }
  };
  walk(null, 0);
  return rows;
}

// Levels from the top down to `id` (a top category is 1, none is 0).
export function levelOf(categories, id) {
  const by = Object.fromEntries(categories.map((c) => [c.id, c]));
  let level = 0;
  for (let at = by[id]; at && level <= categories.length; at = by[at.parent]) level++;
  return level;
}

// Levels of `id` and what is under it (a category with no child is 1).
export function heightOf(categories, id) {
  const below = categories.filter((c) => c.parent === id);
  return 1 + Math.max(0, ...below.map((c) => heightOf(categories, c.id)));
}

// Can `id` go under `parent` without passing the taxonomy's `max_depth`?
export function fits(categories, id, parent, maxDepth) {
  return levelOf(categories, parent) + heightOf(categories, id) <= maxDepth;
}
