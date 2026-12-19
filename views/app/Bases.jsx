import { useEffect, useState } from "preact/hooks";
import { runJob } from "./jobs.js";

// shortcut: the built-in profile ids, copied from telcontar/profiles; kb.init refuses any other.
const PROFILES = ["generic", "is_it_project", "personal_files", "research_papers"];

// Screen 1: the bases tct knows, and a new one (create, open, scan).
export function Bases({ session, navigate, refreshBases, t }) {
  const [bases, setBases] = useState(null);
  const [form, setForm] = useState({ path: "", name: "", profile: "generic" });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const said = (error) => setNote(`${error.code}: ${error.message}`);

  useEffect(() => {
    session.call("kb.list").then((listed) => setBases(listed.bases), said);
  }, [session]);

  const field = (name) => ({
    value: form[name],
    onInput: (event) => setForm({ ...form, [name]: event.currentTarget.value }),
  });

  const create = async (event) => {
    event.preventDefault();
    setBusy(true);
    setNote(t("bases.creating"));
    try {
      const made = await session.call("kb.init", {
        path: form.path.trim(),
        profile: form.profile,
        ...(form.name.trim() ? { name: form.name.trim() } : {}),
      });
      await session.call("kb.open", { path: made.kb_id });
      await runJob(session.call, "kb.scan", { kb: made.kb_id });
      await refreshBases();
      navigate({ kb: made.kb_id, screen: "dashboard" });
    } catch (error) {
      if (error.code === "migration_required") setNote(t("bases.migrate"));
      else said(error);
    }
    setBusy(false);
  };

  return (
    <>
      <h1>{t("bases.title")}</h1>
      {bases === null && <p>{t("app.loading")}</p>}
      {bases?.length === 0 && <p data-testid="no-bases">{t("bases.none")}</p>}
      {bases?.length > 0 && (
        <ul class="app-list" data-testid="bases">
          {bases.map((base) => (
            <li key={base.kb_id}>
              {base.exists ? (
                <button type="button" onClick={() => navigate({ kb: base.kb_id, screen: "dashboard" })}>
                  <bdi>{base.name || base.root}</bdi>
                </button>
              ) : (
                <span>
                  <bdi>{base.name || base.root}</bdi> ({t("bases.missing")})
                </span>
              )}{" "}
              <span class="muted">
                <bdi>{base.root}</bdi>
              </span>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={create} data-testid="new-base">
        <fieldset disabled={busy}>
          <legend>{t("bases.new")}</legend>
          <label class="choice">
            {t("bases.path")} <input required data-testid="base-path" {...field("path")} />
          </label>
          <label class="choice">
            {t("bases.name")} <input data-testid="base-name" {...field("name")} />
          </label>
          <label class="choice">
            {t("bases.profile")}{" "}
            <select data-testid="base-profile" {...field("profile")}>
              {PROFILES.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          </label>
          <div class="actions">
            <button type="submit">{t("bases.create")}</button>
          </div>
        </fieldset>
      </form>
      <p role="status" data-testid="result">
        {note}
      </p>
    </>
  );
}
