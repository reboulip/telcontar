import { useEffect, useRef, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Waiting } from "../shared/parts.jsx";
import { ERRORS, Errors } from "./Errors.jsx";
import { Profile } from "./Profile.jsx";
import { LANGUAGES, Setup } from "./Setup.jsx";
import { Version } from "./Version.jsx";

const MODES = ["policy", "always", "destructive_only", "never"];
const EMPTY = { id: "", base_url: "", model: "", api: "chat_completions", api_version: "", price_input_per_m: "", price_output_per_m: "", use: true };

// Screen 7: the user settings, the base's language pin, the model providers; the profile editor
// opens from here. A machine policy or a base may ask for more approval than the mode chosen here.
export function Settings(props) {
  if (props.route.obj === "profile" && props.kb) return <Profile {...props} />;
  if (props.route.obj === ERRORS) return <Errors {...props} />;
  if (props.route.obj === "setup") {
    const done = async (made) => {
      await Promise.all([props.refresh(), props.refreshBases()]);
      props.navigate(made.kb_id ? { kb: made.kb_id, screen: "dashboard" } : { obj: "" });
    };
    return <Setup session={props.session} language={props.lang} done={done} />;
  }
  return <SettingsForm {...props} />;
}

function SettingsForm({ session, kb, navigate, refresh, update, t }) {
  const [settings, setSettings] = useState(null);
  const [providers, setProviders] = useState(null);
  const [pin, setPin] = useState(null);
  const [remind, setRemind] = useState(null); // days in the trash before the dashboard says it; 0: never
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState(null); // the id of the service the form changes; null: it adds one
  const address = useRef(null);
  const [key, setKey] = useState({ provider: "", key: "" });
  const [runtimes, setRuntimes] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const said = (error) => setNote(problem(error));

  useEffect(() => {
    session.call("settings.get").then((found) => {
      setSettings(found);
      setRuntimes(found.egress.local_runtimes.join(", "));
    }, said);
    session.call("runtime.providers").then(setProviders, said);
    if (kb) session.call("kb.open", { path: kb }).then((found) => {
      setPin(found.lang || "");
      setRemind(found.trash_days ?? null);
    }, said);
  }, [session, kb]);

  useEffect(() => {
    if (editing) address.current?.focus(); // the form is below the list
  }, [editing]);

  const act = async (work, done) => {
    setBusy(true);
    setNote("");
    try {
      setNote(done(await work()));
    } catch (error) {
      said(error);
    }
    setBusy(false);
  };
  const save = (changes) =>
    act(async () => {
      setSettings(await session.call("settings.save", changes));
      await refresh();
    }, () => t("settings.saved"));

  if (!settings) return <Waiting message={note} />;
  // What the machine policy fixes (AM2): shown, never changed here; the daemon refuses it anyway.
  const locked = new Set(settings.locked ?? []);
  const lock = (key) => locked.has(key);
  const mark = (key) => lock(key) && <span class="muted"> {t("settings.locked")}</span>;
  const rows = providers?.providers ?? [];
  const keyOf = key.provider || providers?.active || rows[0]?.id || ""; // the service the key is for
  const field = (name, type = "text") => ({
    type,
    value: form[name],
    onInput: (event) => setForm({ ...form, [name]: event.currentTarget.value }),
  });
  const edit = (row) => {
    const known = Object.keys(EMPTY).filter((name) => name in row);
    setForm({ ...EMPTY, ...Object.fromEntries(known.map((name) => [name, row[name] ?? ""])), use: false }); // in use or not: it stays so
    setKey({ provider: row.id, key: "" });
    setNote("");
    setEditing(row.id);
  };
  const close = () => {
    setForm(EMPTY);
    setEditing(null);
  };
  const remove = () =>
    act(async () => {
      setProviders(await session.call("runtime.provider_remove", { id: editing }));
      setKey({ provider: "", key: "" });
      close();
    }, () => t("settings.removed", { id: editing }));
  const provider = () => {
    const wire = { id: form.id.trim(), base_url: form.base_url.trim(), api: form.api, use: form.use };
    if (!editing && rows.some((row) => row.id === wire.id)) return setNote(t("settings.id_taken", { id: wire.id }));
    for (const name of ["model", "api_version"]) if (form[name].trim()) wire[name] = form[name].trim();
    for (const name of ["price_input_per_m", "price_output_per_m"]) {
      if (String(form[name]).trim()) wire[name] = Number(form[name]);
    }
    return act(async () => {
      setProviders(await session.call("runtime.provider_set", wire));
      close();
    }, () => t("settings.saved"));
  };
  const use = (row) => {
    const wire = { id: row.id, base_url: row.base_url, api: row.api, use: true };
    for (const name of ["model", "api_version", "price_input_per_m", "price_output_per_m"]) {
      if (row[name] !== null) wire[name] = row[name];
    }
    return act(async () => setProviders(await session.call("runtime.provider_set", wire)), () => t("settings.saved"));
  };

  return (
    <>
      <h1>{t("settings.title")}</h1>

      <section class="section">
        <header>
          <h2>{t("settings.general")}</h2>
        </header>
        <fieldset class="fields" disabled={busy}>
          <label class="setting">
            {t("settings.language")}{" "}
            <select
              data-testid="language"
              value={settings.language || ""}
              onChange={(event) => save({ language: event.currentTarget.value })}
            >
              {Object.entries(LANGUAGES).map(([lang, name]) => (
                <option key={lang} value={lang} lang={lang}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          {kb && pin !== null && (
            <label class="setting">
              {t("settings.pin")}{" "}
              <select
                data-testid="pin"
                value={pin}
                onChange={(event) => {
                  const lang = event.currentTarget.value;
                  act(async () => {
                    setPin((await session.call("kb.set_lang", { kb, lang: lang || null })).lang || "");
                    await refresh();
                  }, () => t("settings.saved"));
                }}
              >
                <option value="">{t("settings.follow")}</option>
                {Object.entries(LANGUAGES).map(([lang, name]) => (
                  <option key={lang} value={lang} lang={lang}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {kb && remind !== null && (
            <label class="setting">
              {t("settings.trash_days")}{" "}
              <select
                data-testid="trash-days"
                value={remind}
                onChange={(event) => {
                  const days = Number(event.currentTarget.value);
                  act(async () => setRemind((await session.call("trash.remind", { kb, days })).days), () => t("settings.saved"));
                }}
              >
                {[...new Set([30, 60, 90, 180, 365, remind])].filter(Boolean).sort((a, b) => a - b).map((days) => (
                  <option key={days} value={days}>
                    {t("settings.after_days", { count: days })}
                  </option>
                ))}
                <option value={0}>{t("settings.never")}</option>
              </select>
            </label>
          )}
          <div class="actions">
            {kb && (
              <button type="button" data-testid="edit-profile" onClick={() => navigate({ obj: "profile" })}>
                {t("settings.profile")}
              </button>
            )}
            <button type="button" data-testid="rerun-setup" onClick={() => navigate({ obj: "setup" })}>
              {t("setup.rerun")}
            </button>
          </div>
        </fieldset>
      </section>

      <section class="section">
        <header>
          <h2>{t("settings.approvals")}</h2>
        </header>
        <fieldset class="fields" disabled={busy}>
          {MODES.map((mode) => (
            <label class="choice" key={mode}>
              <input
                type="radio"
                name="approval"
                data-testid={`approval-${mode}`}
                disabled={lock("approval.mode")}
                checked={settings.approval_mode === mode}
                onChange={() => save({ approval_mode: mode })}
              />
              {t(`settings.mode_${mode}`)}
            </label>
          ))}
          <p class="muted">{t(lock("approval.mode") ? "settings.locked" : "settings.approval_hint")}</p>
          {settings.machine_policy && (
            <p class="muted" data-testid="machine-policy">
              {t("settings.machine_policy", { source: settings.machine_policy })}
            </p>
          )}
        </fieldset>
      </section>

      <section class="section">
        <header>
          <h2>{t("settings.providers")}</h2>
          <p>{t("settings.providers_about")}</p>
        </header>
        <div class="fields">
          {rows.length === 0 && <p>{t("settings.none")}</p>}
          <ul class="rows" data-testid="providers" hidden={!rows.length}>
            {rows.map((row) => (
              <li key={row.id}>
                <div class="what">
                  <bdi>{t("settings.provider_line", { id: row.id, model: row.model || "?" })}</bdi>
                  <span class="muted">
                    <bdi>{row.base_url || "?"}</bdi>
                  </span>
                  <span class={row.has_key === false ? "warn" : "muted"}>
                    {row.has_key === null ? t("settings.key_unknown") : t(row.has_key ? "settings.key_yes" : "settings.key_no")}
                    {row.active ? `, ${t("settings.active")}` : ""}
                  </span>
                </div>
                {!row.active && (
                  <button type="button" disabled={busy} onClick={() => use(row)}>
                    {t("settings.use")}
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  data-testid={`check-${row.id}`}
                  onClick={() =>
                    act(
                      () => session.call("runtime.check", { provider: row.id }),
                      (found) => t("settings.checked", { provider: found.provider, model: found.model }),
                    )
                  }
                >
                  {t("settings.check")}
                </button>
                <button type="button" disabled={busy} data-testid={`edit-${row.id}`} onClick={() => edit(row)}>
                  {t("settings.edit")}
                </button>
              </li>
            ))}
          </ul>
          {/* The key sits right under the providers it opens: at the gate it was hard to find. */}
          <form
            data-testid="key-form"
            hidden={!rows.length}
            style={{ marginTop: "18px" }}
            onSubmit={(event) => {
              event.preventDefault();
              const wire = { provider: keyOf, key: key.key };
              setKey({ provider: key.provider, key: "" }); // the key leaves the page's state at once
              act(() => session.call("runtime.key_set", wire), (done) => t("settings.stored", { provider: done.provider }));
            }}
          >
            <fieldset disabled={busy}>
              <h3>{t("settings.key")}</h3>
              <div class="with-key">
                <select
                  aria-label={t("settings.key_provider")}
                  value={keyOf}
                  onChange={(event) => setKey({ ...key, provider: event.currentTarget.value })}
                >
                  {rows.map((row) => (
                    <option key={row.id} value={row.id}>
                      {row.id}
                    </option>
                  ))}
                </select>
                <input
                  type="password"
                  aria-label={t("settings.key")}
                  required
                  autocomplete="off"
                  data-testid="key"
                  value={key.key}
                  onInput={(event) => setKey({ ...key, key: event.currentTarget.value })}
                />
                <button type="submit">{t("settings.store_key")}</button>
              </div>
              <p class="muted">{t("settings.key_hint")}</p>
            </fieldset>
          </form>
          <details key={editing} class="fold" open={Boolean(editing) || (providers !== null && rows.length === 0)}>
            <summary>{editing ? t("settings.edit_provider", { id: editing }) : t("settings.new_provider")}</summary>
            <form
              data-testid="provider-form"
              onSubmit={(event) => {
                event.preventDefault();
                provider();
              }}
            >
              <fieldset disabled={busy}>
                <div class="pair">
                  {!editing && (
                    <label class="choice">
                      {t("settings.id")} <input required data-testid="provider-id" {...field("id")} />
                    </label>
                  )}
                  <label class="choice">
                    {t("settings.model")} <input data-testid="provider-model" {...field("model")} />
                  </label>
                </div>
                <label class="choice">
                  {t("settings.base_url")} <input required ref={address} data-testid="provider-url" {...field("base_url", "url")} />
                </label>
                <div class="pair">
                  <label class="choice">
                    {t("settings.api")}{" "}
                    <select value={form.api} onChange={(event) => setForm({ ...form, api: event.currentTarget.value })}>
                      <option value="chat_completions">Chat Completions</option>
                      <option value="responses">Responses</option>
                    </select>
                  </label>
                  <label class="choice">
                    {t("settings.api_version")} <input {...field("api_version")} />
                  </label>
                  <label class="choice">
                    {t("settings.price_in")} <input min="0" step="any" {...field("price_input_per_m", "number")} />
                  </label>
                  <label class="choice">
                    {t("settings.price_out")} <input min="0" step="any" {...field("price_output_per_m", "number")} />
                  </label>
                </div>
                {!editing && (
                  <label class="choice">
                    <input
                      type="checkbox"
                      checked={form.use}
                      onChange={(event) => setForm({ ...form, use: event.currentTarget.checked })}
                    />
                    {t("settings.use_it")}
                  </label>
                )}
                <div class="actions">
                  <button type="submit" class="main">
                    {t("settings.save_provider")}
                  </button>
                  {editing && (
                    <>
                      <button type="button" data-testid="provider-cancel" onClick={close}>
                        {t("settings.cancel")}
                      </button>
                      <button type="button" class="no" data-testid="provider-remove" onClick={remove}>
                        {t("settings.remove_provider")}
                      </button>
                    </>
                  )}
                </div>
                {!editing && (
                  <p class="muted" style={{ marginTop: "10px" }}>
                    {t("settings.new_provider_hint")}
                  </p>
                )}
              </fieldset>
            </form>
          </details>
        </div>
      </section>

      <section class="section">
        <header>
          <h2>{t("settings.egress")}</h2>
          <p>{t("settings.egress_about")}</p>
        </header>
        <fieldset class="fields" disabled={busy}>
          <label class="choice">
            <select
              data-testid="egress"
              aria-label={t("settings.egress")}
              disabled={lock("egress.mode")}
              value={settings.egress.mode}
              onChange={(event) => save({ egress: { mode: event.currentTarget.value } })}
            >
              <option value="allowed">{t("settings.allowed")}</option>
              <option value="local_only">{t("settings.local_only")}</option>
            </select>
            {mark("egress.mode")}
          </label>
          <label class="choice">
            {t("settings.local_runtimes")}{" "}
            <input
              value={runtimes}
              disabled={lock("egress.local_runtimes")}
              placeholder="mcp:opencode, mcp:vibe"
              onInput={(event) => setRuntimes(event.currentTarget.value)}
            />
            {mark("egress.local_runtimes")}
          </label>
          <button
            type="button"
            disabled={lock("egress.local_runtimes")}
            onClick={() =>
              save({ egress: { local_runtimes: runtimes.split(",").map((s) => s.trim()).filter(Boolean) } })
            }
          >
            {t("settings.save")}
          </button>
        </fieldset>
      </section>

      <section class="section">
        <header>
          <h2>{t("settings.routing")}</h2>
          <p>{t("settings.routing_about")}</p>
        </header>
        <fieldset class="fields" disabled={busy}>
          {Object.entries(settings.routing).map(([task, where]) => (
            <label class="setting" key={task}>
              <span>
                {t.code("settings.task_", task)}
                {mark(`routing.${task}`)}
              </span>
              <select
                data-testid={`routing-${task}`}
                disabled={lock(`routing.${task}`)}
                value={where}
                onChange={(event) => save({ routing: { [task]: event.currentTarget.value } })}
              >
                <option value="local">{t("settings.local")}</option>
                <option value="runtime">{t("settings.runtime")}</option>
              </select>
            </label>
          ))}
        </fieldset>
      </section>

      <Version
        key={update?.latest} // the app may find it after this screen opened
        session={session}
        settings={settings}
        found={update}
        locked={lock("updates.check")}
        save={save}
        t={t}
      />

      <section class="section">
        <header>
          <h2>{t("settings.errors")}</h2>
        </header>
        <div class="fields">
          <button type="button" data-testid="see-errors" onClick={() => navigate({ obj: ERRORS })}>
            {t("settings.errors_see")}
          </button>
        </div>
      </section>

      <section class="section">
        <header>
          <h2>{t("settings.remove")}</h2>
        </header>
        <p class="fields" data-testid="remove-note">
          {t("settings.remove_note")} <code>tct uninstall --all</code>
        </p>
      </section>
      <p role="status" class="toast" data-testid="result">
        {note}
      </p>
    </>
  );
}
