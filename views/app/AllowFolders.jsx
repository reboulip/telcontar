import { useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { runJob } from "./jobs.js";

// Windows protects the folder of a new base: ask it for the permission. telcontar then stops and
// opens again on the base, in a new tab.
export function AllowFolders({ session, base, t }) {
  const [state, setState] = useState(""); // "" | asking | closing
  const [failure, setFailure] = useState("");
  const allow = async () => {
    setState("asking");
    setFailure("");
    try {
      await runJob(session.call, "kb.allow_folders", base);
      setState("closing");
    } catch (error) {
      // No code: nobody answers any more, because telcontar has stopped to open again.
      if (!error.code || error.code === "interrupted") return setState("closing");
      setFailure(problem(error));
      setState("");
    }
  };
  return (
    <section class="panel" role="alert" data-testid="allow-folders">
      <h2>{t("bases.allow_title")}</h2>
      <p>{t(state === "closing" ? "bases.allow_closing" : state ? "bases.allow_asking" : "bases.allow_about")}</p>
      {!state && <p class="muted">{t("bases.allow_other")}</p>}
      {failure && <p class="warn">{failure}</p>}
      {state !== "closing" && (
        <div class="actions">
          <button type="button" class="main" disabled={!!state} onClick={allow}>
            {t("bases.allow")}
          </button>
        </div>
      )}
    </section>
  );
}
