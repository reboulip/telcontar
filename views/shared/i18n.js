// The strings of the views, one JSON file per area and language, inlined at build time.
const files = import.meta.glob("./strings/*.json", { eager: true, import: "default" });

const catalogues = {};
for (const [path, strings] of Object.entries(files)) {
  const [, area, lang] = path.match(/\/([a-z]+)\.([a-z]+)\.json$/);
  for (const [key, text] of Object.entries(strings)) {
    (catalogues[lang] ||= {})[`${area}.${key}`] = text;
  }
}

export function translator(lang) {
  return (key, values = {}) => {
    const text = catalogues[lang]?.[key] ?? catalogues.en[key] ?? key;
    return text.replace(/\{(\w+)\}/g, (_, name) => String(values[name] ?? ""));
  };
}
