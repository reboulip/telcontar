import { useEffect, useLayoutEffect, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { known } from "../shared/phrases.js";
import { Waiting } from "../shared/parts.jsx";
import { SchemaForm } from "../shared/SchemaForm.jsx";
import { Opened } from "./Opened.jsx";
import { talkOf } from "./talk.js";

// What a person sets first, then the lists; the format's own keys come last. A key this page does
// not know goes before those.
const ORDER = [
  ["label", "description", "extends", "naming", "salient_actor_cap", "en", "fr", "de", "required", "importance"],
  ["document_types", "fields", "roles", "capitalisation", "domain_concept_types", "ku_types", "expected_documents"],
  ["taxonomy_templates", "source_weights", "synthesis_template"],
].flat();
const LAST = ["id", "version", "schema"];
const rank = (key) => (ORDER.includes(key) ? ORDER.indexOf(key) : 100 + LAST.indexOf(key));

// The profile editor: the header from the profile schema, the body as Markdown. It edits the
// base's own file (.tct/profile.md), never the merged profile; on a built-in profile, saving
// creates that file, extending the built-in one. A draft of the assistant fills it in: nothing
// is written before the user saves. What is not saved stays in the talk of the base, for the next visit.
export function Profile({ session, kb, lang, navigate, t }) {
  const [file, setFile] = useState(null);
  const [header, setHeader] = useState(null);
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState([]);

  const talk = talkOf(session, kb);
  const show = (found, draft = found) => {
    setFile(found);
    setHeader(draft.header);
    setBody(draft.body);
  };
  useEffect(() => {
    session.call("profile.get", { kb }).then((found) => {
      const draft = talk.profile;
      const mine = draft && "digest" in draft; // else the assistant's
      // The digest of the user's text is the one it was written on: a file changed since is not overwritten.
      show(mine ? { ...found, digest: draft.digest } : found, draft || found);
      if (draft && !mine) setNote(t("profile.proposed"));
    }, (error) => setNote(problem(error)));
  }, [session, kb]);
  useLayoutEffect(() => {
    // before the screen can go: nothing typed is missed
    if (!file) return;
    const same = body === file.body && JSON.stringify(header) === JSON.stringify(file.header);
    talk.profile = same ? null : { header, body, digest: file.digest };
  }, [file, header, body]);

  const save = async () => {
    setBusy(true);
    setNote("");
    setErrors([]);
    try {
      show(await session.call("profile.save", { kb, header, body, digest: file.digest }));
      setNote(t("profile.saved"));
    } catch (error) {
      if (error.data?.reason === "stale_digest") {
        talk.profile = null; // opening it again shows the new file
        setNote(t("profile.stale"));
      } else if (error.data?.errors) {
        setNote(t("profile.invalid"));
        setErrors(error.data.errors);
      } else setNote(problem(error));
    }
    setBusy(false);
  };

  // `/document_types/2/id` in the words of the form.
  const where = (pointer) => {
    const names = pointer.split("/").filter(Boolean);
    const said = names.map((name) => (/^\d+$/.test(name) ? Number(name) + 1 : t.code("profile.field_", name)));
    return said.length ? `${said.join(", ")}${t("plan.colon")}` : "";
  };
  const words = {
    add: t("profile.add"),
    remove: t("profile.remove"),
    none: t("profile.none"),
    label: (key) => t.code("profile.field_", key),
    choice: (type) => t.code("profile.choice_", type),
    rank,
    lang,
    fold: true,
    long: ["synthesis_template"],
  };
  return (
    <Opened t={t} navigate={navigate} to={t("app.settings")}>
      <h1>{t("profile.title")}</h1>
      {!file && <Waiting message={note} />}
      {file && (
        <>
          <p class="lead" data-testid="profile-state">
            {file.profile === "local" ? t("profile.local") : t("profile.new", { parent: file.header.extends })}
          </p>
          <h2>{t("profile.header")}</h2>
          <fieldset class="schema measure" disabled={busy}>
            <SchemaForm schema={file.json_schema} value={header} onChange={setHeader} words={words} />
          </fieldset>
          <h2>{t("profile.body")}</h2>
          <div class="measure">
            <textarea
              aria-label={t("profile.body")}
              data-testid="profile-body"
              rows={12}
              value={body}
              onInput={(event) => setBody(event.currentTarget.value)}
            />
          </div>
          <div class="decision">
            <button type="button" class="main" data-testid="save-profile" disabled={busy} onClick={save}>
              {t("profile.save")}
            </button>
            <p role="status" data-testid="result">
              {note}
            </p>
          </div>
          {errors.length > 0 && (
            <ul data-testid="profile-errors">
              {errors.map((error, index) => (
                <li key={index} class="error">
                  {where(error.pointer)}
                  {known(error.message) ? t.said(error.message) : t("profile.bad_value")}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Opened>
  );
}
