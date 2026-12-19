import { useEffect, useState } from "preact/hooks";
import { SchemaForm } from "../shared/SchemaForm.jsx";
import { Opened } from "./Opened.jsx";

// The profile editor: the header from the profile schema, the body as Markdown. It edits the
// base's own file (.tct/profile.md), never the merged profile; on a built-in profile, saving
// creates that file, extending the built-in one.
export function Profile({ session, kb, navigate, t }) {
  const [file, setFile] = useState(null);
  const [header, setHeader] = useState(null);
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState([]);

  const show = (found) => {
    setFile(found);
    setHeader(found.header);
    setBody(found.body);
  };
  useEffect(() => {
    session.call("profile.get", { kb }).then(show, (error) => setNote(`${error.code}: ${error.message}`));
  }, [session, kb]);

  const save = async () => {
    setBusy(true);
    setNote("");
    setErrors([]);
    try {
      show(await session.call("profile.save", { kb, header, body, digest: file.digest }));
      setNote(t("profile.saved"));
    } catch (error) {
      if (error.data?.reason === "stale_digest") setNote(t("profile.stale"));
      else if (error.data?.errors) {
        setNote(t("profile.invalid"));
        setErrors(error.data.errors);
      } else setNote(`${error.code}: ${error.message}`);
    }
    setBusy(false);
  };

  const words = { add: t("profile.add"), remove: t("profile.remove"), none: t("profile.none") };
  return (
    <Opened t={t} navigate={navigate}>
      <h1>{t("profile.title")}</h1>
      {!file && <p>{note || t("app.loading")}</p>}
      {file && (
        <>
          <p data-testid="profile-state">
            {file.profile === "local" ? t("profile.local") : t("profile.new", { parent: file.header.extends })}
          </p>
          <fieldset disabled={busy}>
            <legend>{t("profile.header")}</legend>
            <SchemaForm schema={file.json_schema} value={header} onChange={setHeader} words={words} />
          </fieldset>
          <label class="choice">
            {t("profile.body")}
            <textarea
              data-testid="profile-body"
              rows={12}
              style={{ width: "100%" }}
              value={body}
              onInput={(event) => setBody(event.currentTarget.value)}
            />
          </label>
          <div class="actions">
            <button type="button" data-testid="save-profile" disabled={busy} onClick={save}>
              {t("profile.save")}
            </button>
          </div>
          <p role="status" data-testid="result">
            {note}
          </p>
          {errors.length > 0 && (
            <ul data-testid="profile-errors">
              {errors.map((error, index) => (
                <li key={index} class="error">
                  <code>{error.pointer || "/"}</code> {error.message}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Opened>
  );
}
