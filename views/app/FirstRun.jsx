import { translator } from "../shared/i18n.js";

const LANGUAGES = { en: "English", fr: "Français", de: "Deutsch" };

// The first run: the language of the app (config.toml `language`). Each choice is in its own
// language, since the user may not read the browser's one.
export function FirstRun({ choose, busy }) {
  return (
    <section class="first-run" data-testid="first-run">
      {Object.entries(LANGUAGES).map(([lang, name]) => {
        const t = translator(lang);
        return (
          <div key={lang} lang={lang}>
            <h2>{t("app.first_run")}</h2>
            <p>{t("app.first_run_hint")}</p>
            <button type="button" disabled={busy} onClick={() => choose(lang)}>
              {name}
            </button>
          </div>
        );
      })}
    </section>
  );
}
