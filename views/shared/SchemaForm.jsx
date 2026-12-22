import { useState } from "preact/hooks";

// A form generated from a JSON Schema, for what schema-v1.json uses only: $ref, anyOf (with null),
// const, enum, string, integer, number, boolean, array, an object with properties, and a map
// (additionalProperties). The server checks the result; the form only shapes it.
// `words` = { add, remove, none }: the form's own three words, in the page's language. A page may
// also give { label(key), choice(type), rank(key), lang, fold, long }: its names for the fields,
// their order, the language of the items' names, lists that start folded, and the long texts.

const nameOf = (ref) => ref.split("/").at(-1);

export function deref(root, node) {
  let found = node || {};
  while (found.$ref) found = root.$defs[nameOf(found.$ref)] || {};
  return found;
}

const kindOf = (value) => {
  if (value === null || value === undefined) return "null";
  if (Array.isArray(value)) return "array";
  if (typeof value === "number") return "number";
  return typeof value; // string, boolean, object
};

const typeOf = (node) => {
  if (node.enum) return "string";
  if (node.type === "integer") return "number";
  return node.type;
};

// The value a new field starts with.
const hasDefault = (node) => node.default !== undefined && node.default !== null;

export function initial(root, node) {
  const found = deref(root, node);
  if ("const" in found) return found.const;
  if (hasDefault(found)) return found.default;
  if (found.anyOf) return initial(root, found.anyOf.find((b) => deref(root, b).type !== "null"));
  if (found.enum) return found.enum[0];
  if (found.type === "string") return "";
  if (found.type === "integer" || found.type === "number") return found.minimum ?? 0;
  if (found.type === "boolean") return false;
  if (found.type === "array") return [];
  if (found.type === "object") {
    const required = found.required || [];
    const keys = Object.entries(found.properties || {}).filter(
      ([key, property]) => required.includes(key) || hasDefault(deref(root, property)),
    );
    return Object.fromEntries(keys.map(([key, property]) => [key, initial(root, property)]));
  }
  return null;
}

function Choice({ root, node, value, onChange, label, words, name, long }) {
  const branches = node.anyOf.filter((b) => deref(root, b).type !== "null");
  const nullable = branches.length < node.anyOf.length;
  const current = branches.findIndex((b) => typeOf(deref(root, b)) === kindOf(value));
  if (branches.length === 1 && !nullable) {
    return <Field root={root} node={branches[0]} value={value} onChange={onChange} label={label} words={words} name={name} />;
  }
  const only = deref(root, branches[0]);
  if (branches.length === 1 && ["string", "integer", "number"].includes(only.type)) {
    // one plain value or none: an empty field says none
    return <Field root={root} node={only} value={value} onChange={onChange} label={label} words={words} name={name} long={long} />;
  }
  const pick = (event) => {
    const index = Number(event.currentTarget.value);
    onChange(index < 0 ? undefined : initial(root, branches[index]));
  };
  return (
    <div class="schema-choice">
      <label>
        {label}{" "}
        <select value={current} onChange={pick} aria-label={label ? undefined : name}>
          {nullable && <option value={-1}>{words.none}</option>}
          {branches.map((b, index) => {
            const found = deref(root, b);
            return (
              <option key={index} value={index}>
                {words.choice?.(found.title || found.type) ?? (found.title || found.type)}
              </option>
            );
          })}
        </select>
      </label>
      {current >= 0 && (
        <Field root={root} node={branches[current]} value={value} onChange={onChange} label="" words={words} name={label || name} />
      )}
    </div>
  );
}

// The items of a list or of a map. An item of one value is one line; an item with several fields
// folds under its name, so a long list reads at a glance.
function Items({ label, items, words, onAdd, onRemove }) {
  const [fresh, setFresh] = useState(-1); // the item just added opens
  return (
    <details class="schema-items" open={!words.fold}>
      <summary>
        {label} {items.length > 0 && <span class="muted">{items.length}</span>}
      </summary>
      <ul>
        {items.map(({ title, plain, body }, index) => {
          const remove = (
            <button type="button" class="plain" aria-label={`${words.remove} ${title}`} onClick={() => onRemove(index)}>
              {words.remove}
            </button>
          );
          return (
            <li key={index} class={plain ? "schema-line" : ""}>
              {plain ? (
                <>
                  {body}
                  {remove}
                </>
              ) : (
                <details open={!words.fold || index === fresh}>
                  <summary>{title}</summary>
                  {body}
                  {remove}
                </details>
              )}
            </li>
          );
        })}
      </ul>
      <button
        type="button"
        onClick={() => {
          setFresh(items.length);
          onAdd();
        }}
      >
        {words.add}
      </button>
    </details>
  );
}

const isPlain = (root, node) => ["string", "integer", "number"].includes(deref(root, node).type);
const titled = (item, words) => {
  const label = item?.label;
  return (typeof label === "string" ? label : label?.[words.lang] || label?.en) || item?.id;
};

function List({ root, node, value, onChange, label, words, name }) {
  const items = Array.isArray(value) ? value : [];
  const set = (index, next) => onChange(items.map((item, i) => (i === index ? next : item)));
  const plain = isPlain(root, node.items);
  return (
    <Items
      label={label || name}
      words={words}
      onAdd={() => onChange([...items, initial(root, node.items)])}
      onRemove={(index) => onChange(items.filter((_, i) => i !== index))}
      items={items.map((item, index) => {
        const place = `${label || name} ${index + 1}`;
        return {
          plain,
          title: (plain ? item : titled(item, words)) || place,
          body: <Field root={root} node={node.items} value={item} onChange={(next) => set(index, next)} label="" words={words} name={place} />,
        };
      })}
    />
  );
}

function MapOf({ root, node, value, onChange, label, words, name }) {
  const entries = Object.entries(value || {});
  const rebuild = (next) => onChange(Object.fromEntries(next));
  const set = (index, entry) => rebuild(entries.map((e, i) => (i === index ? entry : e)));
  const add = () => {
    let n = entries.length + 1;
    while (`new_${n}` in (value || {})) n += 1;
    rebuild([...entries, [`new_${n}`, initial(root, node.additionalProperties)]]);
  };
  const plain = isPlain(root, node.additionalProperties);
  return (
    <Items
      label={label || name}
      words={words}
      onAdd={add}
      onRemove={(index) => rebuild(entries.filter((_, i) => i !== index))}
      items={entries.map(([key, item], index) => ({
        plain,
        title: key,
        body: (
          <>
            <input class="schema-key" aria-label={`${label || name} ${index + 1}`} value={key} onChange={(event) => set(index, [event.currentTarget.value, item])} />
            <Field root={root} node={node.additionalProperties} value={item} onChange={(next) => set(index, [key, next])} label="" words={words} name={key} />
          </>
        ),
      }))}
    />
  );
}

function Fields({ root, node, value, onChange, label, words }) {
  const set = (key, next) => {
    const copy = { ...(value || {}) };
    if (next === undefined) delete copy[key];
    else copy[key] = next;
    onChange(copy);
  };
  const fields = Object.entries(node.properties);
  if (words.rank) fields.sort(([a], [b]) => words.rank(a) - words.rank(b));
  const body = fields.map(([key, property]) => (
    <Field
      key={key}
      root={root}
      node={property}
      value={value?.[key]}
      onChange={(next) => set(key, next)}
      label={words.label?.(key) ?? (deref(root, property).title || property.title || key)}
      words={words}
      long={words.long?.includes(key)}
    />
  ));
  if (!label) return <div class="schema-object">{body}</div>;
  return (
    <fieldset>
      <legend>{label}</legend>
      {body}
    </fieldset>
  );
}

export function Field({ root, node, value, onChange, label, words, name, long }) {
  const found = deref(root, node);
  const props = { root, node: found, value, onChange, label, words, name, long };
  const aria = label ? undefined : name; // a field with no visible label is named by its place
  if (found.anyOf) return <Choice {...props} />;
  if ("const" in found) {
    return (
      <p class="schema-const">
        {label} <code>{JSON.stringify(found.const)}</code>
      </p>
    );
  }
  if (found.type === "array") return <List {...props} />;
  if (found.type === "object") {
    return found.properties ? <Fields {...props} /> : <MapOf {...props} />;
  }
  if (found.type === "boolean") {
    return (
      <label class="choice">
        <input type="checkbox" aria-label={aria} checked={value === true} onChange={(e) => onChange(e.currentTarget.checked)} />{" "}
        {label}
      </label>
    );
  }
  if (found.enum) {
    return (
      <label class="choice">
        {label}{" "}
        <select value={value ?? ""} aria-label={aria} onChange={(e) => onChange(e.currentTarget.value || undefined)}>
          <option value="">{words.none}</option>
          {found.enum.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      </label>
    );
  }
  if (long) {
    return (
      <label class="choice">
        {label}
        <textarea rows={8} aria-label={aria} value={value ?? ""} onInput={(e) => onChange(e.currentTarget.value || undefined)} />
      </label>
    );
  }
  const number = found.type === "integer" || found.type === "number";
  return (
    <label class="choice">
      {label}{" "}
      <input
        type={number ? "number" : "text"}
        aria-label={aria}
        step={found.type === "integer" ? 1 : "any"}
        min={found.minimum}
        maxLength={found.maxLength}
        value={value ?? ""}
        onInput={(event) => {
          const text = event.currentTarget.value;
          if (text === "") onChange(undefined);
          else onChange(number ? Number(text) : text);
        }}
      />
    </label>
  );
}

export function SchemaForm({ schema, value, onChange, words }) {
  return <Field root={schema} node={schema} value={value} onChange={onChange} label="" words={words} />;
}
