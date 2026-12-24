import { useState } from "preact/hooks";
import { translator } from "../shared/i18n.js";
import { Star, Waiting } from "../shared/parts.jsx";
import { useView } from "../shared/useView.js";
import { descendants, fits, moveUnder, newId, treeOf } from "./edit.js";

const LONG = 8; // categories
const ROOT = "";

// A rule in words: its keys all hold ("and"); several rules are alternatives ("or").
const rulesOf = (match) => (match ? (Array.isArray(match) ? match : [match]) : []);
function ruleText(rule, t) {
  const parts = ["folders", "names", "extensions", "types"]
    .filter((key) => rule[key]?.length)
    .map((key) => t(`taxonomy.rule_${key}`, { values: rule[key].join(", ") }));
  return parts.join(` ${t("taxonomy.and")} `);
}

// `data` is the result of kb.taxonomy. Edits stay here until they are saved. `start` (the app only) is
// the button that asks the assistant for a first plan.
export function TaxonomyEditor({ transport, start }) {
  const { envelope, message, busy, act, tell } = useView(transport);
  const [edit, setEdit] = useState(null); // {categories, from} once the user changed something
  const [name, setName] = useState("");
  const [dragged, setDragged] = useState(null); // the category in the hand, and the one under it
  const [over, setOver] = useState(null);
  const drags = transport.kind !== "bridge"; // Claude Desktop passes no drag to a view: the list moves a category there

  if (!envelope) return <Waiting message={message} />;
  const t = translator(envelope.lang);
  const data = envelope.data;
  if (!data.taxonomy)
    return (
      <>
        <h1 data-testid="title">{t("taxonomy.title")}</h1>
        <p class="lead" role="status" data-testid="result">
          {message || t("taxonomy.none")}
        </p>
        {start}
      </>
    );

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
    onDragOver: (event) => {
      event.preventDefault();
      setOver(parent);
    },
    onDrop: (event) => {
      event.preventDefault();
      event.stopPropagation();
      setDragged(null);
      setOver(null);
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

  const drag = {
    onDragEnd: () => setDragged(null),
    onDragLeave: () => setOver(null),
  };
  const waits = data.status === "draft" && !edit;
  const first = !drags && data.status === "draft" && categories.length > LONG; // as for a long plan
  const decision = (
    <div class={`decision${first ? " first" : ""}`} hidden={!edit && data.status !== "draft" && !message}>
      <button class="main" data-testid="save" hidden={!edit} disabled={busy || !edit} onClick={save}>
        {t("taxonomy.save")}
      </button>
      <button data-testid="discard" hidden={!edit} disabled={busy || !edit} onClick={() => setEdit(null)}>
        {t("taxonomy.discard")}
      </button>
      <button
        class="yes"
        data-testid="validate"
        hidden={Boolean(edit) || data.status !== "draft"}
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
      {data.status === "draft" && (
        <p class="aside" data-testid="validate-hint">
          {t(edit ? "taxonomy.save_hint" : "taxonomy.validate_hint")}
        </p>
      )}
      <p role="status" data-testid="result">
        {message}
      </p>
    </div>
  );
  return (
    <>
      <h1 data-testid="title">{t("taxonomy.title")}</h1>
      <p class={waits ? "awaits" : "muted"} data-testid="state">
        {waits && <Star />}
        {t(edit ? "taxonomy.editing" : `taxonomy.status_${data.status}`, { version: data.version })}
      </p>
      {data.summary && <p class="lead">{t("taxonomy.summary", data.summary)}</p>}
      {edit && edit.from !== stamp && <p class="warn">{t("taxonomy.changed_elsewhere")}</p>}
      {first && decision}
      <p class="muted measure" data-testid="depth">
        {t(drags ? "taxonomy.intro" : "taxonomy.intro_list")} {t("taxonomy.max_depth", { depth: maxDepth })}
      </p>
      <div class={dragged ? "dragging" : ""} {...drag}>
        <p class={`top-drop${over === ROOT ? " over" : ""}`} aria-hidden="true" data-testid="root-drop" {...dropOn(ROOT)}>
          {t("taxonomy.drop_top")}
        </p>
        <ul class="tree" data-testid="categories">
          {treeOf(categories).map(({ category, depth }) => {
            const below = descendants(categories, category.id);
            const count = counts[category.id];
            const parents = categories.filter(
              (c) => !below.has(c.id) && fits(categories, category.id, c.id, maxDepth),
            );
            return (
              <li
                key={category.id}
                class={`category${over === category.id && dragged !== category.id ? " over" : ""}`}
                data-testid={`category-${category.id}`}
                data-depth={depth}
                style={`--depth: ${depth}`}
                {...dropOn(category.id)}
              >
                <div class="head">
                  {drags && (
                    <span
                      class="grip"
                      draggable
                      aria-hidden="true"
                      onDragStart={(event) => {
                        event.dataTransfer.setData("text/plain", category.id);
                        setDragged(category.id);
                      }}
                    />
                  )}
                  <input
                    aria-label={t("taxonomy.name")}
                    data-testid={`name-${category.id}`}
                    value={category.name}
                    maxLength={120}
                    onInput={(event) => set(category.id, "name", event.currentTarget.value)}
                  />
                  <span class="count" data-testid={`count-${category.id}`}>
                    {!count
                      ? t("taxonomy.new")
                      : count.placed
                        ? t(count.in_place ? "taxonomy.count" : "taxonomy.count_moving", count)
                        : t(below.size > 1 ? "taxonomy.count_below" : "taxonomy.count_none")}
                  </span>
                  <div class="place quietly">
                    <select
                      aria-label={`${t("taxonomy.move_to")}: ${category.name}`}
                      data-testid={`parent-${category.id}`}
                      hidden={!parents.length && !category.parent}
                      value={category.parent || ROOT}
                      onChange={(event) =>
                        change(moveUnder(categories, category.id, event.currentTarget.value, maxDepth))
                      }
                    >
                      <option value={ROOT}>{t("taxonomy.top")}</option>
                      {parents.map((c) => (
                        <option key={c.id} value={c.id}>
                          {t("taxonomy.under", { name: c.name })}
                        </option>
                      ))}
                    </select>
                    {below.size === 1 && categories.length > 1 && (
                      <button
                        class="plain"
                        data-testid={`remove-${category.id}`}
                        aria-label={`${t("taxonomy.remove")}: ${category.name}`}
                        onClick={() => change(categories.filter((c) => c.id !== category.id))}
                      >
                        {t("taxonomy.remove")}
                      </button>
                    )}
                  </div>
                </div>
                <div class="intent" data-testid={`intent-${category.id}`}>
                  <label>
                    <span>{t("taxonomy.receives")}</span>
                    <textarea
                      rows={1}
                      data-testid={`definition-${category.id}`}
                      value={category.definition || ""}
                      placeholder={t("taxonomy.to_write")}
                      maxLength={1000}
                      onInput={(event) => set(category.id, "definition", event.currentTarget.value)}
                    />
                  </label>
                  <label>
                    <span>{t("taxonomy.why")}</span>
                    <textarea
                      rows={1}
                      data-testid={`why-${category.id}`}
                      value={category.why || ""}
                      placeholder={t("taxonomy.to_write")}
                      maxLength={500}
                      onInput={(event) => set(category.id, "why", event.currentTarget.value)}
                    />
                  </label>
                  {(category.unless || []).map((u, i) => (
                    <div key={i} data-testid={`unless-${category.id}-${i}`}>
                      {t(u.to ? "taxonomy.unless" : "taxonomy.unless_you", { when: u.when, to: nameOf[u.to] || u.to })}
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
      </div>
      <form class="actions" onSubmit={add}>
        <input
          aria-label={t("taxonomy.new_name")}
          data-testid="new-name"
          placeholder={t("taxonomy.new_name")}
          maxLength={120}
          value={name}
          onInput={(event) => setName(event.currentTarget.value)}
        />
        <button data-testid="add">{t("taxonomy.add")}</button>
      </form>
      {!first && decision}
    </>
  );
}
