import { useState } from "preact/hooks";
import { loading, translator } from "../shared/i18n.js";
import { useView } from "../shared/useView.js";
import { descendants, fits, moveUnder, newId, treeOf } from "./edit.js";

const ROOT = "";

// A rule in words: its keys all hold ("and"); several rules are alternatives ("or").
const rulesOf = (match) => (match ? (Array.isArray(match) ? match : [match]) : []);
function ruleText(rule, t) {
  const parts = ["folders", "names", "extensions", "types"]
    .filter((key) => rule[key]?.length)
    .map((key) => t(`taxonomy.rule_${key}`, { values: rule[key].join(", ") }));
  return parts.join(` ${t("taxonomy.and")} `);
}

// `data` is the result of kb.taxonomy. Edits stay here until they are saved.
export function TaxonomyEditor({ transport }) {
  const { envelope, message, busy, act, tell } = useView(transport);
  const [edit, setEdit] = useState(null); // {categories, from} once the user changed something
  const [name, setName] = useState("");

  if (!envelope) return <p data-testid="result">{message || loading()}</p>;
  const t = translator(envelope.lang);
  const data = envelope.data;
  if (!data.taxonomy) return <p data-testid="result">{message || t("taxonomy.none")}</p>;

  const saved = data.taxonomy;
  const stamp = `${data.version}:${saved.updated_at}`;
  const categories = edit ? edit.categories : saved.categories;
  const counts = Object.fromEntries((data.summary?.by_category || []).map((c) => [c.id, c]));
  const maxDepth = saved.conventions?.max_depth ?? 3;
  const nameOf = Object.fromEntries(categories.map((c) => [c.id, c.name]));
  const set = (id, key, value) =>
    change(categories.map((c) => (c.id === id ? { ...c, [key]: value } : c)));
  const change = (next) => {
    const read = edit?.read ?? saved.updated_at;
    if (next !== categories) setEdit({ categories: next, from: edit?.from ?? stamp, read });
  };

  const dropOn = (parent) => ({
    onDragOver: (event) => event.preventDefault(),
    onDrop: (event) => {
      event.preventDefault();
      event.stopPropagation();
      change(moveUnder(categories, event.dataTransfer.getData("text/plain"), parent, maxDepth));
    },
  });
  const add = (event) => {
    event.preventDefault();
    if (!name.trim()) return;
    change([...categories, { id: newId(categories, name), name: name.trim(), parent: null }]);
    setName("");
  };
  const save = async () => {
    const { physical, root, conventions } = saved;
    const taxonomy = { physical, root, conventions, categories };
    // What the user read, so a save never overwrites what was written since.
    const read = { version: data.version, updated_at: edit.read };
    if (await act("save", { taxonomy, ...read }, t("taxonomy.saved"))) setEdit(null);
  };

  return (
    <>
      <h1 data-testid="title">{t("taxonomy.title", { version: data.version })}</h1>
      <p class="muted" data-testid="state">
        {t(`taxonomy.status_${data.status}`)}
        {data.summary && ` · ${t("taxonomy.summary", data.summary)}`}
      </p>
      {edit && edit.from !== stamp && <p class="warn">{t("taxonomy.changed_elsewhere")}</p>}
      <p class="muted" data-testid="depth">
        {t("taxonomy.intro")} {t("taxonomy.max_depth", { depth: maxDepth })}
      </p>
      <ul class="tree" data-testid="categories">
        <li class="muted" data-testid="root-drop" {...dropOn(ROOT)}>
          {t("taxonomy.top")}
        </li>
        {treeOf(categories).map(({ category, depth }) => {
          const below = descendants(categories, category.id);
          const count = counts[category.id];
          return (
            <li
              key={category.id}
              data-testid={`category-${category.id}`}
              data-depth={depth}
              draggable
              onDragStart={(event) => event.dataTransfer.setData("text/plain", category.id)}
              style={{ marginLeft: `${depth * 18}px` }}
              {...dropOn(category.id)}
            >
              <input
                aria-label={t("taxonomy.name")}
                data-testid={`name-${category.id}`}
                value={category.name}
                maxLength={120}
                onInput={(event) => set(category.id, "name", event.currentTarget.value)}
              />{" "}
              <span class="muted" data-testid={`count-${category.id}`}>
                {count ? t("taxonomy.count", count) : t("taxonomy.new")}
              </span>{" "}
              <select
                aria-label={`${t("taxonomy.move_to")}: ${category.name}`}
                data-testid={`parent-${category.id}`}
                value={category.parent || ROOT}
                onChange={(event) =>
                  change(moveUnder(categories, category.id, event.currentTarget.value, maxDepth))
                }
              >
                <option value={ROOT}>{t("taxonomy.top")}</option>
                {categories
                  .filter((c) => !below.has(c.id) && fits(categories, category.id, c.id, maxDepth))
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
              </select>{" "}
              {below.size === 1 && categories.length > 1 && (
                <button
                  data-testid={`remove-${category.id}`}
                  aria-label={`${t("taxonomy.remove")}: ${category.name}`}
                  onClick={() => change(categories.filter((c) => c.id !== category.id))}
                >
                  {t("taxonomy.remove")}
                </button>
              )}
              <div class="intent" data-testid={`intent-${category.id}`}>
                <label>
                  {t("taxonomy.receives")}{" "}
                  <input
                    data-testid={`definition-${category.id}`}
                    value={category.definition || ""}
                    maxLength={1000}
                    onInput={(event) => set(category.id, "definition", event.currentTarget.value)}
                  />
                </label>
                <label>
                  {t("taxonomy.why")}{" "}
                  <input
                    data-testid={`why-${category.id}`}
                    value={category.why || ""}
                    maxLength={500}
                    onInput={(event) => set(category.id, "why", event.currentTarget.value)}
                  />
                </label>
                {(category.unless || []).map((u, i) => (
                  <div key={i} data-testid={`unless-${category.id}-${i}`}>
                    {t("taxonomy.unless", {
                      when: u.when,
                      to: u.to ? nameOf[u.to] || u.to : t("taxonomy.undecided"),
                    })}
                  </div>
                ))}
                {rulesOf(category.match).length > 0 && (
                  <details>
                    <summary>{t("taxonomy.rules")}</summary>
                    <ul>
                      {rulesOf(category.match).map((rule, i) => (
                        <li key={i}>{(i ? `${t("taxonomy.or")} ` : "") + ruleText(rule, t)}</li>
                      ))}
                    </ul>
                  </details>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      <form class="actions" onSubmit={add}>
        <input
          aria-label={t("taxonomy.name")}
          data-testid="new-name"
          placeholder={t("taxonomy.name")}
          maxLength={120}
          value={name}
          onInput={(event) => setName(event.currentTarget.value)}
        />
        <button data-testid="add">{t("taxonomy.add")}</button>
      </form>
      <div class="actions">
        <button data-testid="save" disabled={busy || !edit} onClick={save}>
          {t("taxonomy.save")}
        </button>
        <button data-testid="discard" disabled={busy || !edit} onClick={() => setEdit(null)}>
          {t("taxonomy.discard")}
        </button>
        <button
          data-testid="validate"
          disabled={busy || Boolean(edit) || data.status !== "draft"}
          onClick={async () => {
            const args = { status: "validated", version: data.version, updated_at: saved.updated_at };
            // Gate G4, R-06: the model goes on (e.g. files the documents) without a word from the user.
            if (await act("save", args, t("taxonomy.validated")))
              tell(t("taxonomy.told_validated", { version: data.version }));
          }}
        >
          {t("taxonomy.validate")}
        </button>
      </div>
      {data.status === "draft" && (
        <p class="muted" data-testid="validate-hint">
          {t("taxonomy.validate_hint")}
        </p>
      )}
      <p role="status" data-testid="result">
        {message}
      </p>
    </>
  );
}
