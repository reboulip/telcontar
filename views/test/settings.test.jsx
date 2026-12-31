// The settings screen, the base's language pin, the providers and the profile editor.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../app/App.jsx";
import { talkOf } from "../app/talk.js";
import { SchemaForm } from "../shared/SchemaForm.jsx";
import { appTransport } from "../shared/adapter.js";
import schema from "../../telcontar/core/profiles/schema-v1.json";

afterEach(cleanup);

function env(hash) {
  const target = new EventTarget();
  let current = hash;
  target.location = {
    get hash() {
      return current;
    },
    set hash(value) {
      current = value;
      target.dispatchEvent(new Event("hashchange"));
    },
  };
  return target;
}

function scripted(answers, calls) {
  const call = async (method, params = {}) => {
    calls.push({ method, params });
    const answer = answers[method];
    if (answer instanceof Error) throw answer;
    return typeof answer === "function" ? answer(params) : answer;
  };
  return { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
}

function world(calls, more = {}) {
  let settings = {
    language: "en",
    routing: { classify: "runtime", entities: "local" },
    egress: { mode: "allowed", local_runtimes: [] },
    approval_mode: "policy",
  };
  let pin = null;
  let providers = { providers: [], active: null };
  return scripted(
    {
      "settings.get": () => settings,
      "settings.save": (p) => {
        settings = { ...settings, ...p, routing: { ...settings.routing, ...p.routing }, egress: { ...settings.egress, ...p.egress } };
        return settings;
      },
      "kb.list": { bases: [{ kb_id: "K1", name: "Projects", root: "/p", exists: true }] },
      "kb.open": () => ({ kb_id: "K1", lang: pin }),
      "kb.set_lang": (p) => {
        pin = p.lang;
        return { kb_id: "K1", lang: pin };
      },
      "runtime.providers": () => providers,
      "runtime.provider_set": (p) => {
        providers = { providers: [{ ...p, has_key: false, active: p.use, price_input_per_m: null, price_output_per_m: null, api_version: null, model: p.model ?? null }], active: p.use ? p.id : null };
        return providers;
      },
      "runtime.key_set": (p) => ({ provider: p.provider, stored: true }),
      "runtime.check": (p) => ({ provider: p.provider, model: "m-1", reasoning_effort: null }),
      "plan.list": { plans: [] },
      "trash.list": { batches: [] },
      "kb.log": { events: [], next_cursor: null },
      ...more,
    },
    calls,
  );
}

describe("the errors", () => {
  const found = { text: "telcontar 2.4.0\n\nERROR x", problems: 1, log_file: "/h/daemon.log", url: "https://github.com/x/y" };

  it("shows the text, copies exactly that, and leads to the public form", async () => {
    const copied = [];
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: async (text) => copied.push(text) } });
    render(<App open={async () => world([], { "logs.report": found })} env={env("#/-/settings")} />);
    fireEvent.click(await waitFor(() => screen.getByTestId("see-errors")));
    fireEvent.click(await waitFor(() => screen.getByTestId("copy-errors")));
    await waitFor(() => screen.getByText("Copied."));
    expect(copied).toEqual([found.text]);
    expect(screen.getByTestId("errors").textContent).toBe(found.text);
    expect(screen.getByText("Open the report form").getAttribute("href")).toBe(found.url);
    vi.unstubAllGlobals();
    cleanup();
    render(<App open={async () => world([], { "logs.report": { ...found, problems: 0 } })} env={env("#/-/settings/errors")} />);
    await waitFor(() => screen.getByText("No error is recorded."));
    expect(screen.queryByTestId("copy-errors")).toBe(null);
  });

  it("an internal error lights the way to them, once", async () => {
    const session = world([], { "logs.report": found });
    render(<App open={async () => session} env={env("#/-/settings")} />);
    await waitFor(() => screen.getByTestId("see-errors"));
    expect(screen.queryByTestId("to-errors")).toBe(null);
    session.onInternal();
    fireEvent.click(await waitFor(() => screen.getByTestId("to-errors")));
    await waitFor(() => screen.getByTestId("errors"));
    expect(screen.queryByTestId("to-errors")).toBe(null);
  });
});

describe("the version", () => {
  const release = { current: "2.0.0", latest: "2.1.0", url: "https://github.com/x/y", how: "msi", command: null };

  it("looks only when asked, then installs and says that telcontar closes", async () => {
    const calls = [];
    let polls = 0;
    const session = world(calls, {
      "update.check": release,
      "update.apply": { job_id: "J1" },
      "job.status": () => {
        if (polls++) throw new TypeError("Failed to fetch"); // the installer stopped the daemon
        return { job_id: "J1", state: "running", progress: { done: 40, total: 160 } };
      },
    });
    render(<App open={async () => session} env={env("#/-/settings")} />);
    await waitFor(() => screen.getByTestId("update-check"));
    expect(calls.some((c) => c.method === "update.check")).toBe(false);
    fireEvent.click(screen.getByTestId("update-check"));
    fireEvent.click(await waitFor(() => screen.getByTestId("update-apply")));
    await waitFor(() => expect(screen.getByTestId("update-progress").textContent).toContain("40 of 160"));
    await waitFor(() => screen.getByTestId("update-closing"));
    expect(calls.find((c) => c.method === "update.apply").params).toEqual({ version: "2.1.0" });
    expect(screen.queryByTestId("update-apply")).toBe(null);
  });

  it("keeps the button after a refusal, and gives a uv install its command", async () => {
    const refused = Object.assign(new Error("no"), { code: "update_failed" });
    render(<App open={async () => world([], { "update.check": release, "update.apply": refused })} env={env("#/-/settings")} />);
    fireEvent.click(await waitFor(() => screen.getByTestId("update-check")));
    fireEvent.click(await waitFor(() => screen.getByTestId("update-apply")));
    await waitFor(() => expect(screen.getByTestId("version").textContent).toContain("(update_failed)"));
    expect(screen.getByTestId("update-apply").disabled).toBe(false);
    cleanup();
    const uv = { ...release, how: "uv", command: "uv tool upgrade telcontar" };
    render(<App open={async () => world([], { "update.check": uv })} env={env("#/-/settings")} />);
    fireEvent.click(await waitFor(() => screen.getByTestId("update-check")));
    await waitFor(() => expect(screen.getByTestId("newer").textContent).toContain(uv.command));
    expect(screen.queryByTestId("update-apply")).toBe(null);
  });

  it("looks at the opening unless the user turned it off, and the header says it", async () => {
    const settings = { language: "en", routing: {}, egress: { mode: "allowed", local_runtimes: [] }, approval_mode: "policy", check_updates: true, version: "2.0.0" };
    const target = env("#/-/bases");
    render(<App open={async () => world([], { "settings.get": settings, "update.check": release })} env={target} />);
    fireEvent.click(await waitFor(() => screen.getByTestId("to-update")));
    await waitFor(() => screen.getByTestId("update-apply"));
    cleanup();
    const calls = [];
    const off = { ...settings, check_updates: false };
    render(<App open={async () => world(calls, { "settings.get": off })} env={env("#/-/settings")} />);
    await waitFor(() => screen.getByTestId("update-check"));
    expect(calls.some((c) => c.method === "update.check")).toBe(false);
    cleanup();
    const locked = { ...settings, check_updates: false, locked: ["updates.check"] };
    render(<App open={async () => world([], { "settings.get": locked })} env={env("#/-/settings")} />);
    await waitFor(() => expect(screen.getByTestId("version").textContent).toContain("Set by your organisation"));
    expect(screen.queryByTestId("update-check")).toBe(null);
  });
});

describe("settings", () => {
  it("saves the language, routing and egress, and pins the base's language", async () => {
    const calls = [];
    render(<App open={async () => world(calls)} env={env("#/K1/settings")} />);
    await waitFor(() => screen.getByTestId("language"));
    fireEvent.change(screen.getByTestId("routing-classify"), { target: { value: "local" } });
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("Saved."));
    expect(calls).toContainEqual({ method: "settings.save", params: { routing: { classify: "local" } } });
    expect(screen.getByLabelText("Text sent out", { selector: "select" })).toBe(
      screen.getByTestId("egress"),
    );
    fireEvent.change(screen.getByTestId("egress"), { target: { value: "local_only" } });
    await waitFor(() => expect(calls.some((c) => c.params.egress?.mode === "local_only")).toBe(true));

    await waitFor(() => screen.getByTestId("pin"));
    fireEvent.change(screen.getByTestId("pin"), { target: { value: "de" } });
    await waitFor(() => expect(calls).toContainEqual({ method: "kb.set_lang", params: { kb: "K1", lang: "de" } }));
    fireEvent.change(screen.getByTestId("language"), { target: { value: "fr" } });
    await waitFor(() => expect(screen.getByTestId("nav-settings").textContent).toBe("Réglages"));
    fireEvent.click(screen.getByTestId("nav-journal")); // a screen of the base: its pin wins
    await waitFor(() => screen.getByTestId("no-applied"));
    expect(screen.getByTestId("no-applied").textContent).toBe("Noch kein Plan angewendet.");
    expect(screen.getByTestId("screen-journal").lang).toBe("de");
    expect(screen.getByTestId("nav-settings").textContent).toBe("Réglages"); // the chrome does not
  });

  it("shows what the machine policy fixes, and the note about removing telcontar", async () => {
    const calls = [];
    const locked = world(calls, {
      "settings.get": () => ({
        language: "en",
        routing: { classify: "runtime", entities: "local" },
        egress: { mode: "local_only", local_runtimes: [] },
        approval_mode: "always",
        locked: ["egress.mode", "routing.classify", "approval.mode"],
        machine_policy: "/etc/telcontar/policy.toml",
      }),
    });
    render(<App open={async () => locked} env={env("#/K1/settings")} />);
    await waitFor(() => screen.getByTestId("egress"));
    expect(screen.getByTestId("egress").disabled).toBe(true);
    expect(screen.getByTestId("routing-classify").disabled).toBe(true);
    expect(screen.getByTestId("routing-entities").disabled).toBe(false);
    expect(screen.getByTestId("machine-policy").textContent).toContain("/etc/telcontar/policy.toml");
    expect(screen.getByTestId("approval-always").checked).toBe(true);
    expect(screen.getByTestId("approval-never").disabled).toBe(true);
    expect(screen.getByTestId("remove-note").textContent).toContain("tct uninstall --all");
  });

  it("edits a service from what it is, and removes it", async () => {
    const calls = [];
    const row = { id: "mine", base_url: "https://old.example", model: "m-1", api: "responses", api_version: null, price_input_per_m: 1.5, price_output_per_m: null, has_key: true, active: true };
    const session = world(calls, {
      "runtime.providers": { providers: [row], active: "mine" },
      "runtime.provider_set": (p) => ({ providers: [{ ...row, ...p }], active: "mine" }),
      "runtime.provider_remove": { providers: [], active: null },
    });
    render(<App open={async () => session} env={env("#/-/settings")} />);
    fireEvent.input(await waitFor(() => screen.getByTestId("provider-id")), { target: { value: "mine" } });
    fireEvent.input(screen.getByTestId("provider-url"), { target: { value: "https://x" } });
    fireEvent.submit(screen.getByTestId("provider-form"));
    expect(screen.getByTestId("result").textContent).toContain("mine is already in the list"); // not replaced unseen
    fireEvent.click(screen.getByTestId("edit-mine"));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId("provider-url")));
    expect(screen.queryByTestId("provider-id")).toBe(null);
    expect(screen.getByTestId("provider-url").value).toBe("https://old.example");
    fireEvent.input(screen.getByTestId("provider-url"), { target: { value: "https://new.example" } });
    fireEvent.submit(screen.getByTestId("provider-form"));
    await waitFor(() => expect(screen.getByTestId("providers").textContent).toContain("https://new.example"));
    expect(calls.filter((c) => c.method === "runtime.provider_set").map((c) => c.params)).toEqual([
      { id: "mine", base_url: "https://new.example", api: "responses", use: false, model: "m-1", price_input_per_m: 1.5 },
    ]);
    fireEvent.click(screen.getByTestId("edit-mine"));
    fireEvent.click(screen.getByTestId("provider-cancel"));
    await waitFor(() => expect(screen.getByTestId("provider-url").value).toBe(""));
    fireEvent.click(screen.getByTestId("edit-mine"));
    fireEvent.click(await waitFor(() => screen.getByTestId("provider-remove")));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("mine is removed, with its key."));
    expect(calls).toContainEqual({ method: "runtime.provider_remove", params: { id: "mine" } });
    expect(screen.getByTestId("providers").hidden).toBe(true);
  });

  it("adds a provider, stores its key without keeping it, and checks it", async () => {
    const calls = [];
    render(<App open={async () => world(calls)} env={env("#/-/settings")} />);
    await waitFor(() => screen.getByTestId("provider-form"));
    expect(screen.queryByTestId("pin")).toBe(null); // no base, no pin
    fireEvent.input(screen.getByTestId("provider-id"), { target: { value: "mine" } });
    fireEvent.input(screen.getByTestId("provider-url"), { target: { value: "https://llm.example/v1" } });
    fireEvent.input(screen.getByTestId("provider-model"), { target: { value: "m-1" } });
    fireEvent.submit(screen.getByTestId("provider-form"));
    await waitFor(() => expect(screen.getByTestId("providers").textContent).toContain("mine: m-1"));
    expect(calls.find((c) => c.method === "runtime.provider_set").params).toEqual({
      id: "mine", base_url: "https://llm.example/v1", api: "chat_completions", use: true, model: "m-1",
    });
    expect(screen.getByLabelText("Access key", { selector: "input" })).toBe(screen.getByTestId("key"));
    expect(screen.getByLabelText("Service of the key").tagName).toBe("SELECT");
    fireEvent.input(screen.getByTestId("key"), { target: { value: "sk-secret" } });
    fireEvent.submit(screen.getByTestId("key-form"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("Key stored for mine."));
    expect(calls).toContainEqual({ method: "runtime.key_set", params: { provider: "mine", key: "sk-secret" } });
    expect(screen.getByTestId("key").value).toBe("");
    fireEvent.click(screen.getByTestId("check-mine"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("mine answers with m-1."));
  });
});

describe("profile editor", () => {
  it("edits the header from the schema and the body, then shows what the server refuses", async () => {
    const calls = [];
    const invalid = Object.assign(new Error("bad"), {
      code: "profile_validation",
      data: { errors: [{ pointer: "/document_types/0/id", message: "bad id" }] },
    });
    let refuse = true;
    const header = { schema: 1, id: "generic_local", version: 1, extends: "generic" };
    const file = { profile: "generic", header, body: "", digest: null, builtins: ["generic"], json_schema: schema };
    const session = world(calls, {
      "profile.get": file,
      "profile.save": (p) => {
        if (refuse) {
          refuse = false;
          throw invalid;
        }
        return { ...file, profile: "local", header: p.header, body: p.body, digest: "d1" };
      },
    });
    render(<App open={async () => session} env={env("#/K1/settings")} />);
    await waitFor(() => screen.getByTestId("edit-profile"));
    fireEvent.click(screen.getByTestId("edit-profile"));
    await waitFor(() => screen.getByTestId("profile-state"));
    expect(screen.getByTestId("profile-state").textContent).toContain("extends the profile generic");
    fireEvent.input(screen.getByTestId("profile-body"), { target: { value: "Our notes." } });
    fireEvent.click(screen.getByTestId("save-profile"));
    await waitFor(() => screen.getByTestId("profile-errors"));
    expect(screen.getByTestId("profile-errors").textContent).toContain("Kinds of documents, 1, Short name: this value is not accepted");
    fireEvent.click(screen.getByTestId("save-profile"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("Profile saved."));
    const sent = calls.filter((c) => c.method === "profile.save").at(-1).params;
    expect(sent).toEqual({ kb: "K1", header, body: "Our notes.", digest: null });
    expect(screen.getByTestId("profile-state").textContent).toContain(".tct/profile.md");
  });

  it("takes the assistant's draft once, and writes nothing before the user saves", async () => {
    const calls = [];
    const header = { schema: 1, id: "generic_local", version: 1, extends: "generic" };
    const file = { profile: "generic", header, body: "", digest: null, builtins: ["generic"], json_schema: schema };
    const session = world(calls, { "profile.get": file, "profile.save": (p) => ({ ...file, ...p }) });
    const draft = { header: { ...header, document_types: [{ id: "quote" }] }, body: "A price before an order." };
    talkOf(session, "K1").profile = draft;
    const draw = () => render(<App open={async () => session} env={env("#/K1/settings/profile")} />);
    draw();
    await waitFor(() => expect(screen.getByTestId("profile-body").value).toBe(draft.body));
    expect(screen.getByTestId("result").textContent).toContain("nothing has changed yet");
    expect(calls.some((c) => c.method === "profile.save")).toBe(false);
    fireEvent.click(screen.getByTestId("save-profile"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("Profile saved."));
    expect(calls.find((c) => c.method === "profile.save").params).toEqual({ kb: "K1", ...draft, digest: null });
    cleanup();
    draw();
    await waitFor(() => expect(screen.getByTestId("profile-body").value).toBe(""));
  });

  it("keeps what the user did not save, but never over a file that changed", async () => {
    const header = { schema: 1, id: "generic_local", version: 1, extends: "generic" };
    let file = { profile: "local", header, body: "", digest: "d1", builtins: ["generic"], json_schema: schema };
    const session = world([], {
      "profile.get": () => file,
      "profile.save": (p) => {
        if (p.digest !== file.digest) throw Object.assign(new Error("stale"), { code: "invalid_argument", data: { reason: "stale_digest" } });
        return (file = { ...file, ...p, digest: "d2" });
      },
    });
    const body = async () => {
      cleanup();
      render(<App open={async () => session} env={env("#/K1/settings/profile")} />);
      return (await waitFor(() => screen.getByTestId("profile-body"))).value;
    };
    const type = (value) => fireEvent.input(screen.getByTestId("profile-body"), { target: { value } });
    await body();
    type("Mine.");
    expect(await body()).toBe("Mine.");
    fireEvent.click(screen.getByTestId("save-profile"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("Profile saved."));
    type("Mine again.");
    file = { ...file, body: "Changed elsewhere.", digest: "d3" };
    expect(await body()).toBe("Mine again.");
    fireEvent.click(screen.getByTestId("save-profile"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("The file changed"));
    expect(await body()).toBe("Changed elsewhere.");
  });

  it("builds lists, maps and either-or fields from the schema", () => {
    let value = { schema: 1, id: "p", version: 1 };
    const words = { add: "Add", remove: "Remove", none: "(none)" };
    const draw = () =>
      render(<SchemaForm schema={schema} value={value} onChange={(next) => (value = next)} words={words} />);
    const { unmount } = draw();
    const list = (name) => [...document.querySelectorAll("summary")].find((l) => l.textContent.startsWith(name)).parentElement;
    fireEvent.click(list("Document Types").querySelector(":scope > button"));
    expect(value.document_types).toEqual([{ id: "" }]);
    unmount();
    const again = draw();
    const label = [...list("Document Types").querySelectorAll("label")]
      .find((l) => l.textContent.startsWith("Label"))
      .querySelector("select");
    fireEvent.change(label, { target: { value: "1" } }); // the label as translations
    expect(value.document_types[0].label).toEqual({});
    again.unmount();
    draw();
    fireEvent.click(list("Source Weights").querySelector(":scope > button"));
    expect(Object.keys(value.source_weights)).toEqual(["new_1"]);
  });
});

const SKILLS = ["tct-a", "tct-b"].map((name) => `Claude Code: copy the skill to /h/skills/${name}/SKILL.md`);

describe("setup wizard", () => {
  it("runs again from the settings with the machine's defaults, a key and a base", async () => {
    const calls = [];
    let stale = true;
    const facts = {
      language: "en",
      runtimes: [
        { id: "claude-code", label: "Claude Code", detected: true, connected: false },
        { id: "opencode", label: "opencode", detected: true, connected: true },
        { id: "cursor", label: "Cursor", detected: false, connected: false },
      ],
      provider: null,
      model_lines: ["this machine: x86_64"],
      fits: { small: true, big: false },
      profiles: ["generic", "personal"],
      default_profile: "generic",
    };
    const session = world(calls, {
      "setup.facts": facts,
      "setup.plan": () => ({ steps: [{ name: "base", changes: ["create a base in /docs"], notes: ["deny rules"] }, { name: "runtimes", changes: SKILLS, notes: [] }], digest: "d1" }),
      "setup.apply": () => {
        if (stale) {
          stale = false;
          throw Object.assign(new Error("changed"), { code: "invalid_argument", data: { reason: "stale_digest" } });
        }
        return { job_id: "J1" };
      },
      "setup.check": (p) => ({ provider: p.provider.id, model: p.provider.model, reasoning_effort: null }),
      "job.status": () => polls++ ? ended : { job_id: "J1", state: "running", progress: { done: 1, total: 6 } },
    });
    let polls = 0;
    const ended = { job_id: "J1", state: "succeeded", result: { steps: [{ name: "base", changes: [], notes: ["a first discovery reads about 8 of its 8 documents"] }], kb_id: "K1" } };
    const where = env("#/-/settings");
    render(<App open={async () => session} env={where} />);
    await waitFor(() => screen.getByTestId("rerun-setup"));
    fireEvent.click(screen.getByTestId("rerun-setup"));
    await waitFor(() => screen.getByTestId("setup"));
    expect(screen.getByTestId("runtime-claude-code").checked).toBe(true); // found: on by default
    expect(screen.getByTestId("runtime-opencode").disabled).toBe(true); // already connected
    expect(screen.queryByTestId("runtime-cursor")).toBe(null); // not on this machine
    expect(screen.queryByTestId("setup-menu")).toBe(null); // not Windows
    expect(screen.getByTestId("model-small").checked).toBe(true);
    expect(screen.getByTestId("model-big").checked).toBe(false); // short for this machine
    fireEvent.click(screen.getByTestId("own-model"));
    fireEvent.input(screen.getByTestId("setup-url"), { target: { value: "https://llm.example/v1" } });
    fireEvent.input(screen.getByTestId("setup-model"), { target: { value: "m-1" } });
    fireEvent.input(screen.getByTestId("setup-key"), { target: { value: "sk-secret" } });
    fireEvent.click(screen.getByTestId("setup-check")); // before anything is saved
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("default answers with m-1."));
    expect(calls.find((c) => c.method === "setup.check").params).toEqual({
      provider: { id: "default", base_url: "https://llm.example/v1", model: "m-1" },
      key: "sk-secret",
    });
    fireEvent.input(screen.getByTestId("setup-base"), { target: { value: "/docs" } });
    fireEvent.click(screen.getByTestId("setup-plan"));
    await waitFor(() => screen.getByTestId("setup-changes"));
    expect(screen.getByTestId("setup-changes").textContent).toContain("create a base in /docs");
    expect(screen.getByTestId("setup-changes").textContent).toContain("Claude Code: copy 2 skills to /h/skills"); // one change, one line
    const sent = {
      answers: {
        language: "en",
        runtimes: ["claude-code"],
        models: ["small"],
        provider: { id: "default", base_url: "https://llm.example/v1", model: "m-1" },
        base: "/docs",
        profile: "generic",
      },
      key: "sk-secret",
    };
    expect(calls).toContainEqual({ method: "setup.plan", params: sent });
    fireEvent.click(screen.getByTestId("setup-apply"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("show the changes again"));
    expect(screen.queryByTestId("setup-changes")).toBe(null); // the user looks at a new plan
    fireEvent.click(screen.getByTestId("setup-plan"));
    await waitFor(() => screen.getByTestId("setup-apply"));
    fireEvent.click(screen.getByTestId("setup-apply"));
    await waitFor(() => screen.getByTestId("setup-progress"));
    expect([...screen.getByTestId("setup-progress").children].map((li) => li.className)).toEqual(["now", "next", "next"]);
    await waitFor(() => screen.getByTestId("setup-done"));
    for (const call of calls.filter((c) => c.method === "setup.apply")) {
      expect(call.params).toEqual({ ...sent, digest: "d1" });
    }
    expect(screen.getByTestId("setup-done").textContent).toContain("a first discovery reads about 8");
    fireEvent.click(screen.getByTestId("setup-finish"));
    await waitFor(() => expect(where.location.hash).toBe("#/K1/dashboard")); // the base it made
  });

  it("offers the right-click menu on Windows, ticked, until it is there", async () => {
    const calls = [];
    const facts = {
      language: "en", runtimes: [], explorer: false, provider: null, model_lines: [], fits: {}, profiles: ["generic"], default_profile: "generic",
    };
    const open = async (found) => {
      const session = world(calls, { "setup.facts": found, "setup.plan": () => ({ steps: [], digest: "d1" }) });
      render(<App open={async () => session} env={env("#/-/settings")} />);
      await waitFor(() => screen.getByTestId("rerun-setup"));
      fireEvent.click(screen.getByTestId("rerun-setup"));
      return waitFor(() => screen.getByTestId("setup-menu"));
    };
    const box = await open(facts);
    expect([box.checked, box.disabled]).toEqual([true, false]);
    fireEvent.click(screen.getByTestId("setup-plan"));
    await waitFor(() => screen.getByTestId("setup-changes"));
    expect(calls.findLast((c) => c.method === "setup.plan").params.answers.explorer).toBe(true);
    cleanup();
    const there = await open({ ...facts, explorer: true });
    expect([there.checked, there.disabled]).toEqual([true, true]);
    fireEvent.click(screen.getByTestId("setup-plan"));
    await waitFor(() => screen.getByTestId("setup-changes"));
    expect(calls.findLast((c) => c.method === "setup.plan").params.answers.explorer).toBe(undefined);
  });

  it("runs again from the provider in use, so showing the changes keeps it as it is", async () => {
    const calls = [];
    const row = {
      id: "work", base_url: "https://llm.example/v1", model: "m-1", api: "responses", api_version: null,
      price_input_per_m: 2, price_output_per_m: 8, has_key: true, active: true,
    };
    const session = world(calls, {
      "setup.facts": {
        language: "en", runtimes: [], provider: "work", model_lines: [], fits: {}, profiles: ["generic"],
        default_profile: "generic",
      },
      "runtime.providers": { providers: [row], active: "work" },
      "setup.plan": { steps: [{ name: "provider", changes: [], notes: [] }], digest: "d1" },
    });
    render(<App open={async () => session} env={env("#/-/settings")} />);
    await waitFor(() => screen.getByTestId("rerun-setup"));
    fireEvent.click(screen.getByTestId("rerun-setup"));
    await waitFor(() => expect(screen.getByTestId("setup-url").value).toBe("https://llm.example/v1"));
    expect(screen.getByTestId("own-model").checked).toBe(true);
    fireEvent.click(screen.getByTestId("setup-plan"));
    await waitFor(() => screen.getByTestId("setup-changes"));
    const [sent] = calls.filter((c) => c.method === "setup.plan");
    expect(sent.params).toEqual({
      answers: {
        language: "en",
        runtimes: [],
        models: [],
        provider: { id: "work", base_url: "https://llm.example/v1", model: "m-1", api: "responses",
                    price_input_per_m: 2, price_output_per_m: 8 },
      },
    }); // no key: the stored one stays
  });
});
