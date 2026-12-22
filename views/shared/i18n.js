import { known, said } from "./phrases.js";

// The strings of the views, one JSON file per area and language, inlined at build time.
const files = import.meta.glob("./strings/*.json", { eager: true, import: "default" });

const catalogues = {};
for (const [path, strings] of Object.entries(files)) {
  const [, area, lang] = path.match(/\/([a-z]+)\.([a-z]+)\.json$/);
  for (const [key, text] of Object.entries(strings)) {
    (catalogues[lang] ||= {})[`${area}.${key}`] = text;
  }
}

const one = (lang, value) => Math.abs(value) === 1 || (lang === "fr" && Number(value) === 0);

// `{name}` is a value; `{name:document|documents}` is the word that agrees with it.
export function translator(lang) {
  const t = (key, values = {}) => {
    const text = catalogues[lang]?.[key] ?? catalogues.en[key] ?? key;
    return text.replace(/\{(\w+)(?::([^|}]*)\|([^}]*))?\}/g, (_, name, single, many) =>
      single === undefined ? String(values[name] ?? "") : one(lang, values[name]) ? single : many,
    );
  };
  // A code of the engine in words; a code this page does not know stays as it is.
  t.code = (prefix, code, values) => (`${prefix}${code}` in catalogues.en ? t(`${prefix}${code}`, values) : code);
  t.said = (text) => said(t, text); // a whole sentence of the engine
  t.percent = (value) => `${Math.round(value * 100)}${lang === "en" ? "%" : " %"}`;
  const format = (iso, options) => {
    const at = new Date(iso);
    return Number.isNaN(at.getTime()) ? String(iso ?? "") : first(new Intl.DateTimeFormat(lang, options).format(at));
  };
  const first = (date) => (lang === "fr" ? date.replace(/^1 (?=\p{L})/u, "1er ") : date); // Intl writes "1 mai"
  t.day = (iso) => format(iso, { dateStyle: "long" });
  t.time = (iso) => format(iso, { timeStyle: "short" });
  t.when = (iso) => format(iso, { dateStyle: "long", timeStyle: "short" });
  return t;
}

// Before the data comes, a view knows the app's language, else the browser's.
let spoken = (globalThis.navigator?.language || "en").slice(0, 2);
export const speak = (lang) => (spoken = lang);
export const loading = (long) => translator(spoken)(long ? "common.loading_long" : "common.loading");

// What a refusal says, in the user's language, then its code for a search in the docs: the sentence
// of this refusal, else the one of its code. The console keeps the engine's words when they are not
// on the page.
export const problem = (error) => {
  const t = translator(spoken);
  if (known(error.message)) return `${t.said(error.message)} (${error.code})`;
  console.info("telcontar:", error.code, error.message);
  if (!error.code) return t("common.unreachable");
  const key = `common.error_${error.code}`;
  return `${t(key in catalogues.en ? key : "common.error_internal")} (${error.code})`;
};
