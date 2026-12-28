import { useEffect, useRef, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Path, Waiting } from "../shared/parts.jsx";
import { talkOf } from "./talk.js";

const MODEL = ["excerpt", "fulltext", "local_classifier", "local_llm"];
const text = (value) => (Array.isArray(value) ? value.join(", ") : String(value ?? ""));
const again = (typed, before) => (Array.isArray(before) ? typed.split(",").map((part) => part.trim()).filter(Boolean) : typed);

// The documents telcontar knows too little about, one at a time: open the file, read it, say what it
// is. What the user saves is their word: it outranks any reading by a model.
export function ByHand({ session, kb, lang, t }) {
  const [list, setList] = useState(null); // doc.by_hand, read once: the list does not move under the user
  const [at, setAt] = useState(0);
  const [round, setRound] = useState(0);
  const talk = talkOf(session, kb);
  useEffect(() => {
    let live = true;
    setList(null);
    setAt(0);
    session.call("doc.by_hand", { kb, lang }).then(
      (found) => {
        if (!live) return;
        setAt(Math.max(0, found.items.findIndex((one) => one.doc_id === talk.byHand?.doc)));
        setList(found);
      },
      (error) => live && setList({ error: problem(error) }),
    );
    return () => {
      live = false;
    };
  }, [session, kb, lang, round]);
  if (!list || list.error) return <Waiting message={list?.error} />;
  const item = list.items[at];
  return (
    <>
      <h1>{t("hand.title")}</h1>
      {item ? (
        <OneDocument key={item.doc_id} {...{ session, kb, t, item, list, at, talk }} next={() => setAt(at + 1)} />
      ) : (
        <>
          <p data-testid="hand-end">{t(list.items.length ? "hand.end" : "hand.empty")}</p>
          {list.items.length > 0 && (
            <button type="button" data-testid="hand-again" onClick={() => setRound(round + 1)}>
              {t("hand.again")}
            </button>
          )}
        </>
      )}
    </>
  );
}

function OneDocument({ session, kb, t, item, list, at, talk, next }) {
  const [known, setKnown] = useState(null); // the fields telcontar has, once read
  const [typed, setTyped] = useState(() => (talk.byHand?.doc === item.doc_id ? talk.byHand.typed : {}));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const file = useRef(null);
  useEffect(() => {
    let live = true;
    if (at) file.current?.focus(); // the next document: the keyboard starts at its top
    session.call("doc.get", { kb, doc: item.doc_id }).then(
      ({ fields }) => live && setKnown(fields),
      (error) => {
        if (!live) return;
        setKnown({});
        setMessage(problem(error));
      },
    );
    return () => {
      live = false;
    };
  }, []);

  const type = (id, value) => {
    const all = { ...typed, [id]: value };
    talk.byHand = { doc: item.doc_id, typed: all }; // another screen and back finds it again
    setTyped(all);
  };
  const leave = () => {
    talk.byHand = null;
    next();
  };

  // What the field cannot show is not what the user confirms: it stays out, and as it was. A date
  // in words, a type that the profile has no more.
  const had = (id) => {
    const value = text(known?.[id]?.value);
    if (id === "type") return list.types.some((one) => one.id === value) ? value : "";
    return id === "date" ? (/^\d{4}-\d{2}-\d{2}/.exec(value)?.[0] ?? "") : value;
  };
  const shown = (id) => typed[id] ?? had(id);
  const filled = list.fields.filter(({ id }) => shown(id).trim());
  const open = async () => {
    setMessage("");
    try {
      await session.call("doc.open", { kb, doc: item.doc_id });
    } catch (error) {
      setMessage(problem(error));
    }
  };
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    const value = (id) => (id in typed ? again(typed[id].trim(), known[id]?.value) : known[id].value);
    const fields = Object.fromEntries(filled.map(({ id }) => [id, { value: value(id), source: "human" }]));
    try {
      await session.call("doc.set_metadata", { kb, doc: item.doc_id, fields });
      leave();
    } catch (error) {
      setMessage(problem(error));
      setBusy(false);
    }
  };
  const control = ({ id }) => {
    const props = { name: id, value: shown(id), disabled: !known || busy, onInput: (e) => type(id, e.currentTarget.value) };
    if (id === "type")
      return (
        <select {...props}>
          <option value="">{t("hand.choose")}</option>
          {list.types.map((type) => (
            <option key={type.id} value={type.id}>
              {type.label || type.id}
            </option>
          ))}
        </select>
      );
    if (id === "summary") return <textarea rows="4" {...props} />;
    return <input type={id === "date" ? "date" : "text"} {...props} />;
  };
  const origin = (id) => {
    const source = !(id in typed) && known?.[id]?.source;
    if (!source || !shown(id)) return "";
    return t(source === "human" ? "hand.from_human" : MODEL.includes(source) ? "hand.from_model" : "hand.from_file");
  };
  return (
    <form class="by-hand" onSubmit={save}>
      <ul class="rows">
        <li>
          <button type="button" class="open" ref={file} data-testid="hand-open" onClick={open}>
            <span class="what">
              <strong>
                <Path path={item.path} />
              </strong>
              <span class="muted">{t.code("hand.reason_", item.reason)}</span>
            </span>
            <span class="act">{t("hand.open")}</span>
          </button>
        </li>
      </ul>
      {list.fields.map((field) => (
        <label class="choice" key={field.id}>
          <span class="named">
            {field.label || t.code("hand.field_", field.id)}
            {field.required && <span class="muted"> ({t("hand.required")})</span>}
          </span>
          {control(field)}
          <span class="muted origin">{origin(field.id)}</span>
        </label>
      ))}
      <div class="decision">
        <button type="submit" class="yes" data-testid="hand-save" disabled={busy || !known || !filled.length}>
          {t("hand.save")}
        </button>
        <button type="button" data-testid="hand-skip" disabled={busy} onClick={leave}>
          {t("hand.skip")}
        </button>
        <p class="aside">{t("hand.place", { at: at + 1, count: list.total })}</p>
        <p role="status" data-testid="result">
          {message}
        </p>
      </div>
    </form>
  );
}
