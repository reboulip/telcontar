// A form generated from a JSON Schema, for what schema-v1.json uses only: $ref, anyOf (with null),
// const, enum, string, integer, number, boolean, array, an object with properties, and a map
// (additionalProperties). The server checks the result; the form only shapes it.
// `words` = { add, remove, none }: the form's own three words, in the page's language.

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

function Choice({ root, node, value, onChange, label, words, name }) {
  const branches = node.anyOf.filter((b) => deref(root, b).type !== "null");
  const nullable = branches.length < node.anyOf.length;
  const current = branches.findIndex((b) => typeOf(deref(root, b)) === kindOf(value));
  if (branches.length === 1 && !nullable) {
    return <Field root={root} node={branches[0]} value={value} onChange={onChange} label={label} words={words} name={name} />;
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
                {found.title || found.type}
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

function List({ root, node, value, onChange, label, words, name }) {
  const items = Array.isArray(value) ? value : [];
  const set = (index, next) => onChange(items.map((item, i) => (i === index ? next : item)));
  return (
    <fieldset>
      <legend>{label}</legend>
      <ol>
        {items.map((item, index) => (
          <li key={index}>
            <Field root={root} node={node.items} value={item} onChange={(next) => set(index, next)} label="" words={words} name={`${label || name} ${index + 1}`} />
            <button type="button" onClick={() => onChange(items.filter((_, i) => i !== index))}>
              {words.remove}
            </button>
          </li>
        ))}
      </ol>
      <button type="button" onClick={() => onChange([...items, initial(root, node.items)])}>
        {words.add}
      </button>
    </fieldset>
  );
}

function MapOf({ root, node, value, onChange, label, words }) {
  const entries = Object.entries(value || {});
  const rebuild = (next) => onChange(Object.fromEntries(next));
  const fresh = () => {
    let n = entries.length + 1;
    while (`new_${n}` in (value || {})) n += 1;
    return `new_${n}`;
  };
  return (
    <fieldset>
      <legend>{label}</legend>
      {entries.map(([key, item], index) => (
        <div key={index} class="schema-entry">
          <input
            aria-label={label}
            value={key}
            onChange={(event) =>
              rebuild(entries.map((e, i) => (i === index ? [event.currentTarget.value, e[1]] : e)))
            }
          />
          <Field
            root={root}
            node={node.additionalProperties}
            value={item}
            onChange={(next) => rebuild(entries.map((e, i) => (i === index ? [e[0], next] : e)))}
            label={key}
            words={words}
          />
          <button type="button" onClick={() => rebuild(entries.filter((_, i) => i !== index))}>
            {words.remove}
          </button>
        </div>
      ))}
      <button
        type="button"
        onClick={() => rebuild([...entries, [fresh(), initial(root, node.additionalProperties)]])}
      >
        {words.add}
      </button>
    </fieldset>
  );
}

function Fields({ root, node, value, onChange, label, words }) {
  const set = (key, next) => {
    const copy = { ...(value || {}) };
    if (next === undefined) delete copy[key];
    else copy[key] = next;
    onChange(copy);
  };
  const body = Object.entries(node.properties).map(([key, property]) => (
    <Field
      key={key}
      root={root}
      node={property}
      value={value?.[key]}
      onChange={(next) => set(key, next)}
      label={deref(root, property).title || property.title || key}
      words={words}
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

export function Field({ root, node, value, onChange, label, words, name }) {
  const found = deref(root, node);
  const props = { root, node: found, value, onChange, label, words, name };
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
