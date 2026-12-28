import { useEffect, useRef, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Waiting } from "../shared/parts.jsx";
import { Opened } from "./Opened.jsx";

export const ERRORS = "errors"; // #/<kb>/settings/errors

// The errors of the log, to read, then to copy into the public form. Nothing is sent from here.
export function Errors({ session, navigate, t }) {
  const [found, setFound] = useState(null);
  const [note, setNote] = useState("");
  const shown = useRef(null);
  useEffect(() => {
    session.call("logs.report").then(setFound, (error) => setNote(problem(error)));
  }, [session]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(found.text);
      setNote(t("settings.errors_copied"));
    } catch {
      getSelection().selectAllChildren(shown.current); // the browser refused: the user copies
      setNote(t("settings.errors_selected"));
    }
  };
  return (
    <Opened t={t} navigate={navigate} to={t("app.settings")}>
      <h1>{t("settings.errors")}</h1>
      {!found && <Waiting message={note} />}
      {found?.problems === 0 && <p>{t("settings.errors_none")}</p>}
      {found?.problems > 0 && (
        <>
          <p>{t("settings.errors_public")}</p>
          <div class="actions">
            <button type="button" class="main" data-testid="copy-errors" onClick={copy}>
              {t("settings.errors_copy")}
            </button>
            <a href={found.url} target="_blank" rel="noreferrer">
              {t("settings.errors_form")}
            </a>
            <span role="status">{note}</span>
          </div>
          <pre class="log" ref={shown} tabIndex={0} aria-label={t("settings.errors")} data-testid="errors">
            {found.text}
          </pre>
        </>
      )}
      {found && (
        <p class="muted">
          {t("settings.errors_file")} <code>{found.log_file}</code>
        </p>
      )}
    </Opened>
  );
}
