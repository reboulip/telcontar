import { useEffect, useState } from "preact/hooks";
import { problem, translator } from "../shared/i18n.js";
import { Emblem, Waiting } from "../shared/parts.jsx";
import { AllowFolders } from "./AllowFolders.jsx";
import { runJob } from "./jobs.js";
import { PickFolder } from "./PickFolder.jsx";

const STEPS = ["language", "runtimes", "explorer", "provider", "models", "base", "check"]; // telcontar/install/setup.py

export const LANGUAGES = { en: "English", fr: "Français", de: "Deutsch" };

// The skills of one assistant are one change, not one line for each file.
const SKILL = /^(.+): copy the skill to (.+)[\\/][^\\/]+[\\/]SKILL\.md$/;
function grouped(lines, t) {
  const key = (line) => SKILL.exec(line)?.slice(1).join("\n");
  const count = (line) => lines.filter((other) => key(other) === key(line)).length;
  return lines
    .filter((line, index) => !key(line) || lines.findIndex((other) => key(other) === key(line)) === index)
    .map((line) => {
      if (!key(line) || count(line) < 2) return t.said(line);
      const [runtime, folder] = key(line).split("\n");
      return t("said.skills", { runtime, folder, count: count(line) });
    });
}

// The setup wizard (AL5b): the steps of `tct setup`, in the app. Step 1 is the language, each
// choice in its own language (the user may not read the browser's one); the rest of the wizard
// speaks the chosen language. Nothing changes until the user has seen the plan and applied it.
// The key stays in this page only until the changes are made, then leaves its state.
export function Setup({ session, language, done }) {
  const [lang, setLang] = useState(language || null);
  const [facts, setFacts] = useState(null);
  const [answers, setAnswers] = useState(null);
  const [own, setOwn] = useState(false); // a model of the user's own for the embedded runtime
  const [key, setKey] = useState("");
  const [plan, setPlan] = useState(null);
  const [applied, setApplied] = useState(null);
  const [at, setAt] = useState(null); // the step that runs, once the changes are being made
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [refused, setRefused] = useState(false); // Windows protects the folder, and telcontar can ask

  useEffect(() => {
    (async () => {
      const found = await session.call("setup.facts");
      // a rerun starts from the provider in use: showing the changes with no edit changes nothing
      const rows = found.provider ? (await session.call("runtime.providers", {})).providers : [];
      // the first time, from the model telcontar 1.x used
      const now = rows.find((row) => row.active) || found.provider_1x || {};
      setFacts(found);
      setOwn(Boolean(now.base_url));
      setAnswers({
        runtimes: found.runtimes.filter((r) => r.detected && !r.connected).map((r) => r.id),
        explorer: found.explorer === false, // offered on Windows, until it is there
        provider: {
          id: found.provider || now.id || "default",
          base_url: now.base_url || "",
          model: now.model || "",
          api: now.api,
          api_version: now.api_version,
          price_input_per_m: now.price_input_per_m ?? "",
          price_output_per_m: now.price_output_per_m ?? "",
        },
        models: Object.entries(found.fits).filter(([, fits]) => fits).map(([name]) => name),
        base: "",
        profile: found.default_profile,
      });
    })().catch((error) => setNote(problem(error)));
  }, [session]);

  if (!lang) return <Languages choose={setLang} />;
  const t = translator(lang);
  if (!facts || !answers) return <Waiting message={note} />;

  const typed = () => {
    const p = answers.provider;
    const provider = { id: p.id.trim(), base_url: p.base_url.trim(), model: p.model.trim() };
    if (p.api) provider.api = p.api; // set in Settings, kept as it is
    if (p.api_version) provider.api_version = p.api_version;
    for (const side of ["price_input_per_m", "price_output_per_m"]) {
      if (String(p[side]).trim()) provider[side] = Number(p[side]);
    }
    return provider;
  };
  const wire = () => {
    const sent = { language: lang, runtimes: answers.runtimes, models: answers.models };
    if (answers.explorer) sent.explorer = true;
    if (own) sent.provider = typed();
    if (answers.base.trim()) Object.assign(sent, { base: answers.base.trim(), profile: answers.profile });
    return { answers: sent, ...(own && key ? { key } : {}) };
  };
  const act = async (work, doing = "working") => {
    setBusy(doing);
    setNote("");
    setRefused(false);
    try {
      await work();
    } catch (error) {
      const stale = error.data?.reason === "stale_digest";
      if (stale) setPlan(null); // the user looks at the new plan first
      setRefused(!!error.data?.can_allow);
      setNote(error.data?.can_allow ? "" : stale ? t("setup.stale") : problem(error));
    }
    setBusy(false);
  };
  const change = (next) => {
    setAnswers((before) => ({ ...before, ...next }));
    setPlan(null); // a changed answer needs a new plan
  };
  const toggle = (list, item, on) => (on ? [...list, item] : list.filter((x) => x !== item));
  const provider = (name) => ({
    value: answers.provider[name],
    onInput: (event) => change({ provider: { ...answers.provider, [name]: event.currentTarget.value } }),
  });

  if (applied) {
    return (
      <section class="setup" data-testid="setup-done" lang={lang}>
        <Emblem size={72} />
        <h1>{t("setup.done")}</h1>
        <ul class="measure">
          {applied.steps
            .filter((step) => step.name === "base" || step.name === "check")
            .flatMap((step) => step.notes.map(t.said))
            .map((line, index) => (
              <li key={index}>{line}</li>
            ))}
        </ul>
        <div class="actions">
        <button type="button" class="main" data-testid="setup-finish" onClick={() => done(applied)}>
          {t("setup.finish")}
        </button>
        </div>
      </section>
    );
  }

  const changes = plan ? plan.steps.flatMap((step) => grouped(step.changes, t)) : [];
  const notes = plan ? plan.steps.flatMap((step) => step.notes.map(t.said)) : [];
  return (
    <section class="setup" data-testid="setup" lang={lang} aria-busy={Boolean(busy)}>
      <h1>{t("setup.title")}</h1>
      <p class="lead">{t("setup.intro")}</p>
      <fieldset class="section" disabled={busy}>
        <header>
          <h2 id="setup-runtimes">{t("setup.runtimes")}</h2>
          <p>{t("setup.runtimes_about")}</p>
        </header>
        <div class="fields" role="group" aria-labelledby="setup-runtimes">
        {facts.runtimes.filter((r) => r.detected || r.connected).length === 0 && <p>{t("setup.no_runtime")}</p>}
        {facts.runtimes
          .filter((r) => r.detected || r.connected)
          .map((r) => (
            <label class="choice" key={r.id}>
              <input
                type="checkbox"
                data-testid={`runtime-${r.id}`}
                disabled={r.connected}
                checked={r.connected || answers.runtimes.includes(r.id)}
                onChange={(event) => change({ runtimes: toggle(answers.runtimes, r.id, event.currentTarget.checked) })}
              />{" "}
              {r.connected ? t("setup.connected", { runtime: r.label }) : t("setup.connect", { runtime: r.label })}
            </label>
          ))}
        </div>
      </fieldset>
      {facts.explorer != null && (
        <fieldset class="section" disabled={busy}>
          <header>
            <h2 id="setup-explorer">{t("setup.explorer")}</h2>
            <p>{t("setup.explorer_about")}</p>
          </header>
          <div class="fields" role="group" aria-labelledby="setup-explorer">
            <label class="choice">
              <input
                type="checkbox"
                data-testid="setup-menu"
                disabled={facts.explorer}
                checked={facts.explorer || answers.explorer}
                onChange={(event) => change({ explorer: event.currentTarget.checked })}
              />{" "}
              {t(facts.explorer ? "setup.explorer_there" : "setup.explorer_add")}
            </label>
          </div>
        </fieldset>
      )}
      <fieldset class="section" disabled={busy}>
        <header>
          <h2 id="setup-provider">{t("setup.provider")}</h2>
          <p>{t("setup.provider_about")}</p>
        </header>
        <div class="fields" role="group" aria-labelledby="setup-provider">
        <label class="choice">
          <input
            type="checkbox"
            data-testid="own-model"
            checked={own}
            onChange={(event) => {
              setOwn(event.currentTarget.checked);
              setPlan(null);
            }}
          />{" "}
          {t("setup.own_model")}
        </label>
        {own && (
          <>
            <label class="choice">
              {t("settings.id")} <input required {...provider("id")} />
            </label>
            <label class="choice">
              {t("settings.base_url")} <input required type="url" data-testid="setup-url" {...provider("base_url")} />
            </label>
            <label class="choice">
              {t("settings.model")} <input required data-testid="setup-model" {...provider("model")} />
            </label>
            <label class="choice">
              {t("setup.key")}{" "}
              <input
                type="password"
                autocomplete="off"
                data-testid="setup-key"
                value={key}
                onInput={(event) => {
                  setKey(event.currentTarget.value);
                  setPlan(null);
                }}
              />
            </label>
            <label class="choice">
              {t("settings.price_in")} <input type="number" min="0" step="any" {...provider("price_input_per_m")} />
            </label>
            <label class="choice">
              {t("settings.price_out")} <input type="number" min="0" step="any" {...provider("price_output_per_m")} />
            </label>
            <button
              type="button"
              data-testid="setup-check"
              disabled={!answers.provider.base_url.trim() || !answers.provider.model.trim()}
              onClick={() =>
                act(async () => {
                  const found = await session.call("setup.check", { provider: typed(), ...(key ? { key } : {}) });
                  setNote(t("settings.checked", { provider: found.provider, model: found.model }));
                }, "checking")
              }
            >
              {t("settings.check")}
            </button>
          </>
        )}
        </div>
      </fieldset>
      <fieldset class="section" disabled={busy}>
        <header>
          <h2 id="setup-models">{t("setup.models")}</h2>
          <p>{t("setup.models_about")}</p>
        </header>
        <div class="fields" role="group" aria-labelledby="setup-models">
        {Object.keys(facts.fits).map((name) => (
          <label class="choice" key={name}>
            <input
              type="checkbox"
              data-testid={`model-${name}`}
              checked={answers.models.includes(name)}
              onChange={(event) => change({ models: toggle(answers.models, name, event.currentTarget.checked) })}
            />{" "}
            {t("setup.download", { model: name })}
          </label>
        ))}
        <details>
          <summary>{t("setup.model_facts")}</summary>
          <ul class="muted model-facts">
            {facts.model_lines.map(t.said).map((line, index) => (
              <li key={index}>{line}</li>
            ))}
          </ul>
        </details>
        </div>
      </fieldset>
      <fieldset class="section" disabled={busy}>
        <header>
          <h2 id="setup-base">{t("setup.base")}</h2>
          <p>{t("setup.base_about")}</p>
        </header>
        <div class="fields" role="group" aria-labelledby="setup-base">
        <label class="choice">
          {t("setup.folder")}{" "}
          <input
            data-testid="setup-base"
            value={answers.base}
            onInput={(event) => change({ base: event.currentTarget.value })}
          />
        </label>
          <PickFolder session={session} onPick={(base) => change({ base })} t={t} />
        {answers.base.trim() && (
          <label class="choice">
            {t("setup.profile")}{" "}
            <select value={answers.profile} onChange={(event) => change({ profile: event.currentTarget.value })}>
              {facts.profiles.map((id) => (
                <option key={id} value={id}>
                  {t.code("bases.profile_", id)}
                </option>
              ))}
            </select>
          </label>
        )}
        </div>
      </fieldset>
      <div class="decision">
        <button
          type="button"
          class={plan ? "" : "main"}
          data-testid="setup-plan"
          disabled={busy}
          onClick={() => act(async () => setPlan(await session.call("setup.plan", wire())))}
        >
          {t("setup.show_plan")}
        </button>
        <p class="aside">{t("setup.safe")}</p>
      </div>
      {plan && (
        <section class="panel" data-testid="setup-changes">
          <h2>{t("setup.changes")}</h2>
          {changes.length === 0 && <p>{t("setup.nothing")}</p>}
          <ul>
            {changes.map((line, index) => (
              <li key={index}>{line}</li>
            ))}
          </ul>
          {notes.length > 0 && (
            <details>
              <summary>{t("setup.notes")}</summary>
              <ul class="muted">
                {notes.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ul>
            </details>
          )}
          <div class="actions">
          <button
            type="button"
            class="yes"
            data-testid="setup-apply"
            disabled={busy}
            onClick={() =>
              act(async () => {
                const sent = { ...wire(), digest: plan.digest };
                const onProgress = (progress) => setAt(progress.done);
                const result = await runJob(session.call, "setup.apply", sent, { onProgress }).finally(() => setAt(null));
                setKey(""); // the key leaves the page's state once the changes are made
                setApplied(result);
              })
            }
          >
            {changes.length ? t("setup.apply") : t("setup.finish")}
          </button>
          </div>
          {at !== null && (
            <>
              <p class="working">{t("setup.working")}</p>
              <ol class="progress" data-testid="setup-progress">
                {STEPS.map((name, index) => ({ name, index }))
                  .filter(({ name }) => name === "check" || plan.steps.some((s) => s.name === name && s.changes.length))
                  .map(({ name, index }) => {
                    const state = index < at ? "done" : index === at ? "now" : "next";
                    return (
                      <li key={name} class={state} aria-current={state === "now" ? "step" : undefined}>
                        <span>{t(`setup.step_${name}`)}</span> <span class="muted">{t(`setup.state_${state}`)}</span>
                      </li>
                    );
                  })}
              </ol>
            </>
          )}
        </section>
      )}
      {refused && (
        <AllowFolders session={session} base={{ path: answers.base.trim(), profile: answers.profile }} t={t} />
      )}
      <p role="status" class="toast" data-testid="result">
        {at !== null ? "" : busy ? t(`setup.${busy}`) : note}
      </p>
    </section>
  );
}

function Languages({ choose }) {
  return (
    <section class="first-run" data-testid="first-run">
      <Emblem size={128} />
      <h1>telcontar</h1>
      <ul class="rows">
        {Object.entries(LANGUAGES).map(([lang, name]) => (
          <li key={lang} lang={lang}>
            <span>{translator(lang)("app.first_run")}</span>
            <button type="button" onClick={() => choose(lang)}>
              {name}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
