import { useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { runJob } from "./jobs.js";

// Settings, "Version": look for a newer release, then install it (an MSI install) or say how.
// `found` is what the app saw when it opened, unless the user turned that off.
export function Version({ session, settings, found, locked, save, t }) {
  const [release, setRelease] = useState(found);
  const [state, setState] = useState(""); // "" | checking | installing | closing
  const [progress, setProgress] = useState(null);
  const [failure, setFailure] = useState("");

  const check = async () => {
    setState("checking");
    setFailure("");
    try {
      setRelease(await session.call("update.check"));
    } catch (error) {
      setFailure(problem(error));
    }
    setState("");
  };
  const install = async () => {
    setState("installing");
    setFailure("");
    try {
      await runJob(session.call, "update.apply", { version: release.latest }, { onProgress: setProgress });
      setState("closing");
    } catch (error) {
      // No code: nobody answers any more, because the installer has stopped telcontar.
      if (!error.code || error.code === "interrupted") return setState("closing");
      setFailure(problem(error));
      setState("");
    }
    setProgress(null);
  };

  const newer = release?.latest;
  return (
    <section class="section" data-testid="version">
      <header>
        <h2>{t("settings.version")}</h2>
        <p>{t("settings.version_now", { version: settings.version })}</p>
      </header>
      <div class="fields">
        {locked ? (
          <p>{t("settings.locked")}</p>
        ) : (
          <>
            <div role="status">
              {release && !newer && <p data-testid="up-to-date">{t("settings.up_to_date")}</p>}
              {state === "closing" && <p data-testid="update-closing">{t("settings.update_closing")}</p>}
              {state === "installing" && (
                <p data-testid="update-progress">
                  {progress?.total ? t("settings.update_progress", progress) : t("settings.update_starting")}
                </p>
              )}
              {failure && <p class="warn">{failure}</p>}
            </div>
            {newer && state !== "closing" && (
              <div data-testid="newer">
                <p>
                  {t("settings.newer", { version: newer })}{" "}
                  <a href={release.url} target="_blank" rel="noreferrer">
                    {t("settings.release_page")}
                  </a>
                </p>
                {release.how === "msi" && (
                  <>
                    <button type="button" class="main" data-testid="update-apply" disabled={!!state} onClick={install}>
                      {t("settings.update_apply", { version: newer })}
                    </button>
                    <p class="muted">{t("settings.update_note")}</p>
                  </>
                )}
                {release.command && (
                  <p>
                    {t("settings.update_command")} <code>tct daemon --stop</code>, <code>{release.command}</code>
                  </p>
                )}
              </div>
            )}
            {!newer && (
              <button type="button" data-testid="update-check" disabled={!!state} onClick={check}>
                {t(state === "checking" ? "settings.update_checking" : "settings.update_check")}
              </button>
            )}
            <label class="choice">
              <input
                type="checkbox"
                data-testid="check-updates"
                checked={settings.check_updates}
                disabled={!!state}
                onChange={(event) => save({ check_updates: event.currentTarget.checked })}
              />
              {t("settings.check_updates")}
            </label>
            <p class="muted">{t("settings.check_updates_hint")}</p>
          </>
        )}
      </div>
    </section>
  );
}
