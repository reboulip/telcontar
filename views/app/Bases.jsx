import { useEffect, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Waiting } from "../shared/parts.jsx";
import { AllowFolders } from "./AllowFolders.jsx";
import { runJob } from "./jobs.js";
import { PickFolder } from "./PickFolder.jsx";

// shortcut: the built-in profile ids, copied from telcontar/profiles; kb.init refuses any other.
const PROFILES = ["generic", "is_it_project", "personal_files", "research_papers"];

// Screen 1: the bases tct knows, and a new one (create, open, scan).
export function Bases({ session, navigate, refreshBases, t }) {
  const [bases, setBases] = useState(null);
  const [form, setForm] = useState({ path: "", name: "", profile: "generic" });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [old, setOld] = useState(""); // the folder of a 1.x base, once the user tried to add it
  const [refused, setRefused] = useState(false); // Windows protects the folder, and telcontar can ask
  const said = (error) => setNote(problem(error));

  useEffect(() => {
    session.call("kb.list").then((listed) => setBases(listed.bases), said);
  }, [session]);

  // Off the list only: the folder and its .tct stay, and opening the base again lists it again.
  const forget = (id) =>
    session.call("kb.forget", { kb_id: id }).then(() => {
      setBases((before) => before.filter((base) => base.kb_id !== id));
      return refreshBases();
    }, said);

  const change = (name, value) => {
    setOld("");
    setRefused(false);
    setForm((before) => ({ ...before, [name]: value }));
  };
  const field = (name) => ({ value: form[name], onInput: (event) => change(name, event.currentTarget.value) });

  const create = async (event) => {
    event.preventDefault();
    setBusy(true);
    setOld("");
    setRefused(false);
    setNote(t("bases.creating"));
    try {
      const made = old
        ? await session.call("kb.migrate", { path: old })
        : await session.call("kb.init", {
            path: form.path.trim(),
            profile: form.profile,
            ...(form.name.trim() ? { name: form.name.trim() } : {}),
          });
      await session.call("kb.open", { path: made.root }); // by its folder: an id is known only once opened
      await runJob(session.call, "kb.scan", { kb: made.kb_id });
      await refreshBases();
      navigate({ kb: made.kb_id, screen: "dashboard" });
    } catch (error) {
      if (error.code === "migration_required") {
        setOld(error.data?.path || form.path.trim());
        setNote("");
      } else if (error.data?.can_allow) {
        setRefused(true);
        setNote("");
      } else said(error);
    }
    setBusy(false);
  };

  if (!bases) return <Waiting message={note} />;
  return (
    <>
      <h1>{t("bases.title")}</h1>
      <p class="lead" data-testid={bases.length ? undefined : "no-bases"}>
        {t(bases.length ? "bases.about" : "bases.none")}
      </p>
      {bases.length > 0 && (
        <ul class="rows bases" data-testid="bases">
          {bases.map((base) => {
            const what = (
              <span class="what">
                <strong>
                  <bdi>{base.name || base.root.split(/[\\/]/).at(-1)}</bdi>
                </strong>
                <span class="muted">
                  <bdi>{base.root}</bdi>
                </span>
              </span>
            );
            return (
              <li key={base.kb_id}>
                {base.exists ? (
                  <button type="button" class="open" onClick={() => navigate({ kb: base.kb_id, screen: "dashboard" })}>
                    {what}
                  </button>
                ) : (
                  <div class="what gone">
                    {what}
                    <span class="warn">{t("bases.missing")}</span>
                  </div>
                )}
                {!base.open && (
                  <button
                    type="button"
                    class="plain"
                    data-testid="forget"
                    title={t("bases.forget_hint")}
                    onClick={() => forget(base.kb_id)}
                  >
                    {t("bases.forget")}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <form class="aside-form" onSubmit={create} data-testid="new-base">
        <fieldset disabled={busy}>
          <h2>{t("bases.new")}</h2>
          <p class="muted">{t("bases.new_about")}</p>
          <label class="choice">
            {t("bases.path")} <input required data-testid="base-path" placeholder={t("bases.path_example")} {...field("path")} />
          </label>
          <PickFolder session={session} onPick={(path) => change("path", path)} t={t} />
          <div class="pair">
            <label class="choice">
              {t("bases.name")} <input data-testid="base-name" {...field("name")} />
            </label>
            <label class="choice">
              {t("bases.profile")}{" "}
              <select data-testid="base-profile" {...field("profile")}>
                {PROFILES.map((id) => (
                  <option key={id} value={id}>
                    {t(`bases.profile_${id}`)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {old && (
            <p role="alert" data-testid="migrate">
              {t("bases.migrate", { folder: old })}
            </p>
          )}
          <div class="actions">
            <button type="submit" class="main">
              {t(old ? "bases.migrate_do" : "bases.create")}
            </button>
          </div>
        </fieldset>
      </form>
      {refused && (
        <AllowFolders
          session={session}
          base={{ path: form.path.trim(), profile: form.profile, ...(form.name.trim() ? { name: form.name.trim() } : {}) }}
          t={t}
        />
      )}
      <p role="status" class="toast" data-testid="result">
        {note}
      </p>
    </>
  );
}
