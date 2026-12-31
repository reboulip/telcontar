// The app page: its session, its first run, its screens, and the views it opens as the user.
import { createHmac } from "node:crypto";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App, KEEP_ALIVE_MS, after, parseRoute, routeOf } from "../app/App.jsx";
import { Bases } from "../app/Bases.jsx";
import { SCREENS } from "../app/screens.js";
import { openSession } from "../app/session.js";
import { Trash, useOldTrash } from "../app/Trash.jsx";
import { PlanReview } from "../plan/PlanReview.jsx";
import { appTransport } from "../shared/adapter.js";
import { translator } from "../shared/i18n.js";
import bundle from "./fixtures/bundle.json";
import bundles from "./fixtures/bundles.json";
import plan from "./fixtures/plan-preview.json";
import status from "./fixtures/status.json";
import taxonomy from "./fixtures/taxonomy.json";

afterEach(cleanup);

const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });

// The daemon's answer to /api/prove: it knows the signature "sign" of the tokens "….sign".
const proves = (init, signature = "sign") =>
  reply(200, { proof: createHmac("sha256", signature).update(JSON.parse(init.body).nonce).digest("hex") });

function storage() {
  const items = new Map();
  return { getItem: (k) => items.get(k) ?? null, setItem: (k, v) => items.set(k, v) };
}

describe("session", () => {
  it("trades the boot code once, leaves the address bar clean and keeps the token", async () => {
    const sent = [];
    const fetch = async (url, init) => {
      sent.push({ url, headers: init.headers, body: JSON.parse(init.body) });
      if (url === "/api/session") return sent.length === 1 ? reply(200, { token: "app-token" }) : reply(403, { code: "bad_token" });
      return reply(200, { bases: [] });
    };
    const history = { replaceState: vi.fn() };
    const location = { search: "?t=boot", pathname: "/app", hash: "#/-/bases" };
    const kept = storage();
    const session = await openSession({ location, history, fetch, storage: kept });
    expect(history.replaceState).toHaveBeenCalledWith(null, "", "/app#/-/bases");
    expect(await session.call("kb.list")).toEqual({ bases: [] });
    expect(sent[1]).toMatchObject({ url: "/api/call/kb.list", headers: { "X-Tct-Token": "app-token" }, body: { params: {} } });
    // A reload: the code is spent, the tab's token goes on.
    const again = await openSession({ location, history, fetch, storage: kept });
    await again.call("kb.list");
    expect(sent.at(-1).headers["X-Tct-Token"]).toBe("app-token");
    expect(again.view("plan", "P", "K")).toBe(again.view("plan", "P", "K"));
  });

  it("tells the app when the system refused a write, in a call or in a job", async () => {
    const data = { path: "/d", can_allow: true };
    const answers = {
      "/api/session": reply(200, { token: "x" }),
      "/api/call/note.save": reply(403, { code: "write_refused", message: "no", data }),
      "/api/call/job.status": reply(200, { state: "failed", error: { code: "write_refused", data } }),
      "/api/call/kb.status": reply(200, { data }),
    };
    const location = { search: "?t=boot", pathname: "/app", hash: "" };
    const session = await openSession({ location, history: null, fetch: async (url) => answers[url], storage: storage() });
    session.onRefused = vi.fn();
    await session.call("kb.status");
    expect(session.onRefused).not.toHaveBeenCalled();
    await expect(session.call("note.save")).rejects.toMatchObject({ code: "write_refused" });
    await session.call("job.status");
    expect(session.onRefused.mock.calls).toEqual([["/d"], ["/d"]]);
  });

  it("tells the app of an internal error, in a call or in a job, and of no other", async () => {
    const answers = {
      "/api/session": reply(200, { token: "x" }),
      "/api/call/kb.check": reply(409, { code: "internal", message: "no" }),
      "/api/call/kb.scan": reply(409, { code: "job_running", message: "no" }),
      "/api/call/job.status": reply(200, { state: "failed", error: { code: "internal" } }),
    };
    const location = { search: "?t=boot", pathname: "/app", hash: "" };
    const session = await openSession({ location, history: null, fetch: async (url) => answers[url], storage: storage() });
    session.onInternal = vi.fn();
    await expect(session.call("kb.scan")).rejects.toMatchObject({ code: "job_running" });
    expect(session.onInternal).not.toHaveBeenCalled();
    await expect(session.call("kb.check")).rejects.toMatchObject({ code: "internal" });
    await session.call("job.status");
    expect(session.onInternal).toHaveBeenCalledTimes(2);
  });

  it("waits for the next address in the app's own window only", async () => {
    const sent = [];
    const fetch = async (url, init) => {
      if (url === "/api/prove") return proves(init);
      sent.push([url, init.headers["X-Tct-Token"]]);
      return reply(200, url === "/api/window" ? { url: "/next" } : { token: "x", window: "w.sign" });
    };
    const tab = await openSession({ location: { search: "?t=boot", pathname: "/app", hash: "" }, history: null, fetch, storage: storage() });
    expect(tab.nextAddress).toBe(null);
    const kept = storage();
    const location = { search: "?t=boot&w=1", pathname: "/app", hash: "" };
    const own = await openSession({ location, history: null, fetch, storage: kept });
    expect(await own.nextAddress()).toBe("/next");
    expect(sent.at(-1)).toEqual(["/api/window", "w.sign"]);
  });

  it("renews its session after a restart of the daemon, and only with the daemon that knows it", async () => {
    let key = 1; // the daemon that answers
    let signature = "sign";
    const got = [];
    const fetch = async (url, init) => {
      if (url === "/api/prove") return proves(init, signature);
      const given = init.headers["X-Tct-Token"];
      got.push(given);
      if (url === "/api/session") {
        if (given !== undefined && given !== "w.sign") return reply(403, { code: "bad_token" });
        return reply(200, { token: `app-${key}`, window: "w.sign" });
      }
      return given === `app-${key}` ? reply(200, { bases: [] }) : reply(403, { code: "bad_token" });
    };
    const location = { search: "?t=boot", pathname: "/app", hash: "" };
    const session = await openSession({ location, history: null, fetch, storage: storage() });
    key = 2;
    expect(await session.call("kb.list")).toEqual({ bases: [] });
    key = 3;
    signature = "another program on its port";
    got.length = 0;
    await expect(session.call("kb.list")).rejects.toMatchObject({ code: "bad_token" });
    expect(got).toEqual(["app-2"]); // void with that daemon; the lasting token was not sent
  });

  it("refuses a spent code in a new tab", async () => {
    const fetch = async () => reply(403, { code: "bad_token", message: "used" });
    const location = { search: "?t=boot", pathname: "/app", hash: "" };
    await expect(openSession({ location, history: null, fetch, storage: storage() })).rejects.toMatchObject({ code: "bad_token" });
  });
});

describe("routes", () => {
  it("round-trips a route, with or without a base", () => {
    expect(parseRoute("#/K1/plans/P1")).toEqual({ kb: "K1", screen: "plans", obj: "P1" });
    expect(parseRoute("")).toEqual({ kb: "", screen: "", obj: "" });
    expect(routeOf({ kb: "", screen: "settings", obj: "" })).toBe("#/-/settings");
    expect(SCREENS.map((s) => s.id)).toEqual(["bases", "dashboard", "dialogue", "plans", "taxonomy", "reviews", "journal", "explore", "settings"]);
    expect(SCREENS.every((s) => /^[a-z]+$/.test(s.area))).toBe(true);
  });
});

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

function fakeSession(language, calls) {
  let settings = { language, routing: {}, egress: {}, approval_mode: "always" };
  const answers = {
    "settings.get": () => settings,
    "settings.save": (params) => (settings = { ...settings, ...params }),
    "setup.facts": () => ({ language, runtimes: [], provider: null, model_lines: [], fits: {}, profiles: ["generic"], default_profile: "generic" }),
    "setup.plan": (params) => ({ steps: [{ name: "language", changes: [`set language = ${params.answers.language}`], notes: [] }], digest: "d1" }),
    "setup.apply": (params) => {
      settings = { ...settings, language: params.answers.language };
      return { job_id: "J1" };
    },
    "job.status": () => ({ job_id: "J1", state: "succeeded", result: { steps: [{ name: "check", changes: [], notes: ["egress mode: allowed"] }] } }),
    "kb.list": () => ({ bases: [{ kb_id: "K1", name: "Projects", root: "/p", exists: true, open: false }] }),
    "kb.open": () => ({ kb_id: "K1" }),
    "doc.by_hand": () => ({ total: 0, unread: 0, items: [], fields: [], types: [] }),
    "trash.old": () => ({ days: 60, batches: [], files: 0 }),
    "naming.survey": () => ({ to_rename: 0, left_aside: {} }),
    "plan.list": () => ({ plans: [{ plan_id: plan.plan_id, title: "Tidy", state: "previewed", ops: 3 }], skipped: 0 }),
    "kb.policy": () => ({ versions: [{ version: 1, status: "approved" }, { version: 2, status: "proposed" }] }),
    "view.load": (params) => ({ view: params.view, id: params.id, kb: params.kb, lang: "en", data: plan }),
  };
  const call = async (method, params = {}) => {
    calls.push({ method, params });
    return answers[method](params);
  };
  return { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
}

describe("app", () => {
  it("runs the setup wizard at the first run, its first step the language", async () => {
    const calls = [];
    render(<App open={async () => fakeSession(null, calls)} env={env("")} />);
    await waitFor(() => screen.getByTestId("first-run"));
    fireEvent.click(screen.getByText("Français"));
    await waitFor(() => screen.getByTestId("setup"));
    expect(screen.getByText("Configurer telcontar")).toBeTruthy(); // the wizard speaks French now
    fireEvent.click(screen.getByTestId("setup-plan"));
    await waitFor(() => screen.getByTestId("setup-changes"));
    fireEvent.click(screen.getByTestId("setup-apply"));
    await waitFor(() => screen.getByTestId("setup-done"));
    fireEvent.click(screen.getByTestId("setup-finish"));
    await waitFor(() => screen.getByTestId("nav-plans"));
    const answers = { language: "fr", runtimes: [], models: [] };
    expect(calls).toContainEqual({ method: "setup.plan", params: { answers } });
    expect(calls).toContainEqual({ method: "setup.apply", params: { answers, digest: "d1" } });
    expect(screen.getByTestId("nav-plans").textContent).toBe("Plans");
    expect(screen.getByTestId("nav-settings").textContent).toBe("Réglages");
  });

  it("empties the old trash of a base after a question, and says when it cannot", async () => {
    const calls = [];
    const fake = fakeSession("en", calls);
    let locked = true;
    const answers = {
      "trash.old": () => ({ days: 60, batches: ["B1"], files: 3 }),
      "trash.empty_old": () => {
        if (locked) throw Object.assign(new Error("a file is in use"), { code: "internal" });
        return { purged: ["B1"], files: 3 };
      },
    };
    const call = async (method, params) => {
      if (!answers[method]) return fake.call(method, params);
      calls.push({ method, params });
      return answers[method]();
    };
    const session = { call };
    const Row = () => {
      const old = useOldTrash(session, "K1");
      return old && <Trash session={session} kb="K1" old={old} t={translator("en")} />;
    };
    render(<Row />);
    await waitFor(() => screen.getByText("3 files have been in the trash for more than 60 days."));
    fireEvent.click(screen.getByTestId("trash-empty"));
    screen.getByText("Delete 3 files for good? You will not be able to restore them.");
    fireEvent.click(screen.getByText("Keep"));
    expect(calls.some((c) => c.method === "trash.empty_old")).toBe(false);
    const confirm = async () => {
      fireEvent.click(screen.getByTestId("trash-empty"));
      fireEvent.click(screen.getByTestId("trash-confirm"));
    };
    await confirm();
    await waitFor(() => expect(screen.getByTestId("trash-old").querySelector(".warn")).toBeTruthy());
    locked = false;
    await confirm();
    await waitFor(() => screen.getByText("3 files deleted."));
    expect(calls).toContainEqual({ method: "trash.empty_old", params: { kb: "K1", batches: ["B1"] } });
  });

  it("keeps a rejected plan apart from the ones that wait", async () => {
    const session = fakeSession("en", []);
    const plans = ["Tidy", "Refused"].map((title) => ({ plan_id: title, title, state: "previewed", ops: 3, rejected: title === "Refused" }));
    const call = (method, params) => (method === "plan.list" ? Promise.resolve({ plans, skipped: 0 }) : session.call(method, params));
    render(<App open={async () => ({ ...session, call })} env={env("#/K1/plans")} />);
    await waitFor(() => screen.getByTestId("rejected"));
    expect(screen.getByTestId("plans").textContent).not.toContain("Refused");
    expect(screen.getByTestId("rejected").textContent).toContain("Refused");
  });

  it("shows the screen of the next launch, and opens a new session when the old one is over", async () => {
    const calls = [];
    const session = fakeSession("en", calls);
    const base = session.call;
    let over = false;
    session.call = (method, params) =>
      over && method === "settings.get" ? Promise.reject(Object.assign(new Error("over"), { code: "bad_token" })) : base(method, params);
    const next = [];
    session.nextAddress = () => new Promise((resolve) => next.push(resolve));
    const where = env("#/-/bases");
    where.location.replace = vi.fn();
    render(<App open={async () => session} env={where} />);
    await waitFor(() => expect(next.length).toBe(1));
    next[0]("http://127.0.0.1:5/app?t=b&w=1#/K1/plans");
    await waitFor(() => expect(where.location.hash).toBe("#/K1/plans"));
    await waitFor(() => expect(next.length).toBe(2));
    next[1]("http://127.0.0.1:5/app?t=b&w=1"); // not on a base: the window keeps its screen
    await waitFor(() => expect(next.length).toBe(3));
    expect(where.location.hash).toBe("#/K1/plans");
    expect(where.location.replace).not.toHaveBeenCalled();
    over = true;
    next[2]("http://127.0.0.1:5/app?t=c&w=1#/K1/dashboard");
    await waitFor(() => expect(where.location.replace).toHaveBeenCalledWith("http://127.0.0.1:5/app?t=c&w=1#/K1/dashboard"));
  });

  it("keeps the daemon awake while it is open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const session = Object.assign(fakeSession("en", []), { renew: vi.fn(async () => {}) });
      render(<App open={async () => session} env={env("#/-/bases")} />);
      await waitFor(() => screen.getByTestId("nav-plans"));
      expect(session.renew).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(KEEP_ALIVE_MS);
      expect(session.renew).toHaveBeenCalledTimes(1); // well inside the daemon's idle timeout
    } finally {
      vi.useRealTimers();
    }
  });

  it("names a base made since the page opened", async () => {
    const session = fakeSession("en", []);
    const base = session.call;
    let listed = [];
    session.call = (method, params) => (method === "kb.list" ? Promise.resolve({ bases: listed }) : base(method, params));
    const where = env("#/-/bases");
    render(<App open={async () => session} env={where} />);
    await waitFor(() => screen.getByTestId("nav-plans"));
    listed = [{ kb_id: "K1", name: "New", root: "/n", exists: true, open: true }];
    where.location.hash = "#/K1/plans";
    await waitFor(() => expect(document.title).toBe("New - telcontar"));
  });

  it("starts a screen again on another base, one already open too", async () => {
    const calls = [];
    const session = fakeSession("en", calls);
    const base = session.call;
    session.call = (method, params) =>
      method === "kb.open" ? (calls.push({ method, params }), Promise.resolve({ kb_id: params.path })) : base(method, params);
    const where = env("#/K1/dialogue");
    render(<App open={async () => session} env={where} />);
    await waitFor(() => screen.getByTestId("text"));
    where.location.hash = "#/K2/dialogue";
    await waitFor(() => expect(calls).toContainEqual({ method: "kb.open", params: { path: "K2" } }));
    await waitFor(() => screen.getByTestId("text"));
    fireEvent.input(screen.getByTestId("text"), { target: { value: "a draft about K2" } });
    where.location.hash = "#/K1/dialogue"; // open already: no loading screen in between
    await waitFor(() => expect(screen.getByTestId("text").value).toBe(""));
  });

  it("offers the way back to a conversation only to who comes from it", () => {
    const go = (...hashes) => hashes.map(parseRoute).reduce(after).from || "";
    expect(go("#/K1/dialogue/C1", "#/K1/settings/profile")).toBe("C1");
    expect(go("#/K1/dialogue/C1", "#/K1/plans/P1", "#/K1/plans")).toBe("C1");
    expect(go("#/K1/dialogue/C1", "#/K1/plans/P1", "#/K1/journal")).toBe("");
    expect(go("#/K1/dialogue", "#/K1/plans")).toBe("");
    expect(go("#/K1/dialogue/discover", "#/K1/plans")).toBe("");
    expect(go("#/K1/dialogue/C1", "#/K2/plans")).toBe("");
  });

  it("shows the way back, and clears the refused folder with the screen", async () => {
    const session = fakeSession("en", []);
    const where = env("#/K1/dialogue/C1");
    render(<App open={async () => session} env={where} />);
    await waitFor(() => screen.getByTestId("text"));
    where.location.hash = "#/K1/journal";
    fireEvent.click(await waitFor(() => screen.getByTestId("to-dialogue")));
    expect(where.location.hash).toBe("#/K1/dialogue/C1");
    await waitFor(() => screen.getByTestId("to-chats"));
    session.onRefused("/base");
    await waitFor(() => screen.getByTestId("allow-folders"));
    where.location.hash = "#/K1/journal";
    await waitFor(() => screen.getByTestId("to-dialogue"));
    await waitFor(() => expect(screen.queryByTestId("allow-folders")).toBe(null));
  });

  it("needs a base for a base's screens", async () => {
    render(<App open={async () => fakeSession("en", [])} env={env("#/-/plans")} />);
    await waitFor(() => screen.getByTestId("no-base"));
    expect(screen.getByTestId("nav-plans").disabled).toBe(true);
    expect(screen.getByTestId("nav-settings").disabled).toBe(false);
  });

  it("says in words that a base is gone, and shows none in the picker", async () => {
    const base = fakeSession("fr", []);
    const call = async (method, params) => {
      if (method === "kb.open") throw Object.assign(new Error("no base K9"), { code: "kb_not_found" });
      return base.call(method, params);
    };
    render(<App open={async () => ({ ...base, call })} env={env("#/K9/plans")} />);
    await waitFor(() => screen.getByRole("alert"));
    expect(screen.getByRole("alert").textContent).toContain("telcontar ne connaît plus cette base.");
    expect(screen.getByRole("alert").textContent).toContain("(kb_not_found)");
    expect(screen.getByTestId("base-picker").value).toBe("");
  });

  it("opens the base, lists the plans and opens one in the plan view", async () => {
    const calls = [];
    const where = env("#/K1/plans");
    render(<App open={async () => fakeSession("en", calls)} env={where} />);
    await waitFor(() => screen.getByTestId("plans"));
    expect(calls).toContainEqual({ method: "kb.open", params: { path: "K1" } });
    expect(screen.getByText("Automatic filing rules, version 2")).toBeTruthy();
    fireEvent.click(screen.getByText("Tidy"));
    expect(where.location.hash).toBe(`#/K1/plans/${plan.plan_id}`);
    await waitFor(() => screen.getByTestId("title"));
    expect(calls).toContainEqual({ method: "view.load", params: { kb: "K1", view: "plan", id: plan.plan_id } });
    fireEvent.click(screen.getByTestId("back"));
    await waitFor(() => screen.getByTestId("plans"));
  });

  it("opens a bundle from the list of the bundles, comes back to it, and opens the taxonomy", async () => {
    const calls = [];
    const base = fakeSession("en", calls);
    const shown = { bundle, bundles, taxonomy };
    const call = async (method, params = {}) => {
      if (method !== "view.load" || !shown[params.view]) return base.call(method, params);
      calls.push({ method, params });
      return { view: params.view, id: params.id, kb: params.kb, lang: "en", data: shown[params.view] };
    };
    const session = { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
    const where = env("#/K1/reviews/bundles-current");
    render(<App open={async () => session} env={where} />);
    const id = bundles.rows[0].doc_id;
    await waitFor(() => screen.getByTestId(`open-${id}`));
    fireEvent.click(screen.getByTestId(`open-${id}`));
    expect(where.location.hash).toBe(`#/K1/reviews/bundle-${id}`);
    await waitFor(() => screen.getByTestId("role-D2"));
    expect(calls).toContainEqual({ method: "view.load", params: { kb: "K1", view: "bundle", id } });
    fireEvent.click(screen.getByTestId("back"));
    expect(where.location.hash).toBe("#/K1/reviews/bundles-current");
    fireEvent.click(screen.getByTestId("nav-taxonomy"));
    await waitFor(() => screen.getByTestId("count-bills"));
    expect(calls).toContainEqual({ method: "view.load", params: { kb: "K1", view: "taxonomy", id: "current" } });
  });

  it("marks a filing only while some of its documents wait, and folds the ones a newer run replaced", async () => {
    const base = fakeSession("en", []);
    const run = (run_id) => ({ kind: "placement.suggested", data: { run_id, counts: { decided: 1, undecided: 1, documents: 2 } } });
    const rows = {
      R3: [{ doc_id: "D1", decided: "bills" }, { doc_id: "D2", decided: null, sure: true }],
      R2: [{ doc_id: "D2", decided: null }],
      R1: [{ doc_id: "D2", decided: null }, { doc_id: "D9", decided: null }], // D9: in no newer run
    };
    const call = async (method, params = {}) => {
      if (method === "kb.log") return { events: [run("R3"), run("R2"), run("R1")] };
      if (method !== "view.load") return base.call(method, params);
      return { view: params.view, id: params.id, kb: params.kb, lang: "en", data: { rows: rows[params.id] || [] } };
    };
    const session = { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
    render(<App open={async () => session} env={env("#/K1/reviews")} />);
    await waitFor(() => screen.getByTestId("older-runs"));
    const list = screen.getByTestId("reviews");
    expect(screen.getByTestId("older-runs").querySelectorAll("li").length).toBe(1);
    const [newest, other] = [...list.children].slice(-2);
    expect(newest.textContent).toContain("Nothing to decide");
    expect([newest, other].map((row) => Boolean(row.querySelector(".star")))).toEqual([false, true]);
    expect(list.children.length).toBe(6); // the four lists of the whole base, then the runs
  });

  it("opens the batch review of the bundles from the reviews", async () => {
    const calls = [];
    const base = fakeSession("en", calls);
    const call = async (method, params = {}) => {
      if (method === "kb.log") return { events: [] };
      if (method !== "view.load" || params.view !== "bundles") return base.call(method, params);
      calls.push({ method, params });
      return { view: "bundles", id: params.id, kb: params.kb, lang: "en", data: bundles };
    };
    const session = { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
    const where = env("#/K1/reviews");
    render(<App open={async () => session} env={where} />);
    await waitFor(() => screen.getByText("Documents that go together"));
    fireEvent.click(screen.getByText("Documents that go together"));
    expect(where.location.hash).toBe("#/K1/reviews/bundles-current");
    await waitFor(() => expect(calls).toContainEqual({ method: "view.load", params: { kb: "K1", view: "bundles", id: "current" } }));
  });

  it("opens a base again after its first opening failed", async () => {
    const calls = [];
    const base = fakeSession("en", calls);
    let tries = 0;
    const call = async (method, params = {}) => {
      if (method !== "kb.open") return base.call(method, params);
      tries += 1;
      if (tries === 1) throw Object.assign(new Error("not mounted"), { code: "not_found" });
      return { kb_id: params.path, lang: "en" };
    };
    const where = env("#/K1/dashboard");
    render(<App open={async () => ({ call, view: (view, id, kb) => appTransport({ view, id, kb, call }) })} env={where} />);
    await waitFor(() => screen.getByRole("alert"));
    where.location.hash = "#/-/bases";
    await waitFor(() => screen.getByTestId("nav-plans"));
    where.location.hash = "#/K1/dashboard";
    await waitFor(() => expect(tries).toBe(2));
    await waitFor(() => expect(screen.queryByRole("alert")).toBe(null));
  });

  it("tells the user to start again when the session is over", async () => {
    const over = Object.assign(new Error("old"), { code: "bad_token" });
    render(<App open={async () => Promise.reject(over)} env={env("")} />);
    await waitFor(() => screen.getByTestId("app-error"));
    expect(screen.getByTestId("app-error").textContent).toContain("tct app");
  });
});

it("a view the app leaves stops its polling", async () => {
  const stop = vi.fn();
  const transport = {
    kind: "app",
    load: async () => ({ view: "plan", id: plan.plan_id, kb: "K1", lang: "en", data: plan }),
    onData: () => stop,
    act: async () => null,
    tell: async () => {},
  };
  const { unmount } = render(<PlanReview transport={transport} />);
  await waitFor(() => screen.getByTestId("title"));
  unmount();
  await waitFor(() => expect(stop).toHaveBeenCalledTimes(1));
});

describe("bases and journal", () => {
  function scripted(answers, calls) {
    const call = async (method, params = {}) => {
      calls.push({ method, params });
      const answer = answers[method];
      if (answer instanceof Error) throw answer;
      return typeof answer === "function" ? answer(params) : answer;
    };
    return { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
  }
  const base = {
    "settings.get": { language: "en", routing: {}, egress: {}, approval_mode: "policy" },
    // as the engine: a base's id is known only once its folder was opened
    "kb.open": ({ path }) => {
      if (path.startsWith("/")) known.add(path === "/old" ? "K1" : "K2");
      else if (!known.has(path)) throw Object.assign(new Error("no base"), { code: "kb_not_found" });
      return { kb_id: path };
    },
  };
  const known = new Set();
  beforeEach(() => {
    known.clear();
    known.add("K1"); // a base of the list was opened before
  });

  it("offers the journeys on the dashboard, and opens the conversation on the one picked", async () => {
    const where = env("#/K1/dashboard");
    const { call } = fakeSession("en", []);
    const answer = async (method, params) =>
      method === "view.load" ? { view: params.view, id: params.id, kb: params.kb, lang: "en", data: status } : call(method, params);
    const view = (name, id, kb) => appTransport({ view: name, id, kb, call: answer });
    render(<App open={async () => ({ call: answer, view })} env={where} />);
    await waitFor(() => screen.getByTestId("journeys"));
    expect(screen.getByTestId("nav-dialogue").textContent).toBe("Conversations");
    fireEvent.click(screen.getByText("File the documents"));
    await waitFor(() => expect(where.location.hash).toBe("#/K1/dialogue/ventilate"));
  });

  it("creates a base, scans it and opens its dashboard", async () => {
    const calls = [];
    let listed = [];
    const session = scripted(
      {
        ...base,
        "kb.list": () => ({ bases: listed }),
        "kb.init": () => {
          listed = [{ kb_id: "K2", name: "New", root: "/n", exists: true }];
          return { kb_id: "K2", root: "/n" };
        },
        "kb.scan": { job_id: "J1" },
        "job.status": { job_id: "J1", state: "succeeded", result: {} },
        "view.load": (p) => ({ view: p.view, id: p.id, kb: p.kb, lang: "en", data: status }),
      },
      calls,
    );
    const where = env("#/-/bases");
    render(<App open={async () => session} env={where} />);
    await waitFor(() => screen.getByTestId("no-bases"));
    fireEvent.input(screen.getByTestId("base-path"), { target: { value: "/n" } });
    fireEvent.submit(screen.getByTestId("new-base"));
    await waitFor(() => expect(where.location.hash).toBe("#/K2/dashboard"));
    expect(calls.map((c) => c.method)).toEqual(
      expect.arrayContaining(["kb.init", "kb.open", "kb.scan", "job.status"]),
    );
    expect(calls.find((c) => c.method === "kb.init").params).toEqual({ path: "/n", profile: "generic" });
    await waitFor(() => screen.getByTestId("scan"));
    expect(screen.getByTestId("base-picker").textContent).toContain("New");
  });

  it("takes a base off the list without touching its folder", async () => {
    const calls = [];
    let listed = [
      { kb_id: "K1", name: "Gone", root: "/gone", exists: false, open: false },
      { kb_id: "K2", name: "Here", root: "/here", exists: true, open: true },
    ];
    const session = scripted(
      {
        ...base,
        "kb.list": () => ({ bases: listed }),
        "kb.forget": (p) => {
          listed = listed.filter((b) => b.kb_id !== p.kb_id);
          return { kb_id: p.kb_id, forgotten: true };
        },
      },
      calls,
    );
    render(<App open={async () => session} env={env("#/-/bases")} />);
    await waitFor(() => screen.getByTestId("bases"));
    expect(screen.getAllByTestId("forget")).toHaveLength(1); // an open base cannot be forgotten
    fireEvent.click(screen.getByTestId("forget"));
    await waitFor(() => expect(screen.queryByTestId("forget")).toBeNull());
    expect(calls.find((c) => c.method === "kb.forget").params).toEqual({ kb_id: "K1" });
    expect(screen.getByTestId("bases").textContent).not.toContain("Gone");
  });

  it("offers to migrate a 1.x folder, and scans it", async () => {
    const old = Object.assign(new Error("1.x"), { code: "migration_required", data: { path: "/old" } });
    const calls = [];
    const session = scripted(
      {
        ...base,
        "kb.list": { bases: [] },
        "kb.init": old,
        "kb.migrate": { kb_id: "K1", root: "/old", status: "migrated" },
        "kb.scan": { job_id: "J1" },
        "job.status": { state: "succeeded", result: {} },
      },
      calls,
    );
    render(<App open={async () => session} env={env("#/-/bases")} />);
    await waitFor(() => screen.getByTestId("no-bases"));
    fireEvent.input(screen.getByTestId("base-path"), { target: { value: "/old" } });
    fireEvent.submit(screen.getByTestId("new-base"));
    await waitFor(() => expect(screen.getByTestId("migrate").textContent).toContain("/old"));
    expect(calls.some((c) => c.method === "kb.migrate")).toBe(false); // not before the second click
    fireEvent.submit(screen.getByTestId("new-base"));
    await waitFor(() => expect(calls.some((c) => c.method === "kb.scan")).toBe(true));
    expect(calls.find((c) => c.method === "kb.migrate").params).toEqual({ path: "/old" });
  });

  it("asks Windows for a protected folder, and says it opens again", async () => {
    const calls = [];
    const refusal = Object.assign(new Error("refused"), { code: "write_refused", data: { path: "/d", can_allow: true } });
    const session = scripted(
      {
        ...base,
        "kb.list": { bases: [] },
        "kb.init": refusal,
        "kb.allow_folders": { job_id: "J1" },
        "job.status": { state: "succeeded", result: {} },
      },
      calls,
    );
    render(<App open={async () => session} env={env("#/-/bases")} />);
    await waitFor(() => screen.getByTestId("no-bases"));
    fireEvent.input(screen.getByTestId("base-path"), { target: { value: "/d" } });
    fireEvent.submit(screen.getByTestId("new-base"));
    const panel = await waitFor(() => screen.getByTestId("allow-folders"));
    expect(calls.some((c) => c.method === "kb.allow_folders")).toBe(false); // not before the click
    fireEvent.click(panel.querySelector("button"));
    await waitFor(() => expect(panel.textContent).toContain("opens again"));
    expect(calls.find((c) => c.method === "kb.allow_folders").params).toEqual({ path: "/d", profile: "generic" });
  });

  it("asks for the folder of an open base on any of its screens", async () => {
    const session = fakeSession("en", []);
    render(<App open={async () => session} env={env("#/K1/plans")} />);
    await waitFor(() => expect(session.onRefused).toBeTruthy());
    expect(screen.queryByTestId("allow-folders")).toBe(null);
    session.onRefused("/d");
    await waitFor(() => screen.getByTestId("allow-folders"));
    fireEvent.click(screen.getByTestId("nav-bases"));
    await waitFor(() => expect(screen.queryByTestId("allow-folders")).toBe(null));
  });

  it("starts the journey an empty screen talks about", async () => {
    const answers = { ...base, "kb.list": { bases: [{ kb_id: "K1", name: "P", root: "/p", exists: true }] }, "plan.list": { plans: [], skipped: 0 }, "kb.policy": { versions: [] }, "view.load": { view: "taxonomy", id: "current", kb: "K1", lang: "en", data: { taxonomy: null } } };
    for (const [screenId, journey] of [["plans", "ventilate"], ["taxonomy", "taxonomy"]]) {
      const where = env(`#/K1/${screenId}`);
      render(<App open={async () => scripted({ ...answers, "runtime.chats": { chats: [] }, "runtime.providers": { providers: [] } }, [])} env={where} />);
      await waitFor(() => screen.getByTestId("start"));
      fireEvent.click(screen.getByTestId("start"));
      expect(where.location.hash).toBe(`#/K1/dialogue/${journey}`);
      cleanup();
    }
  });

  it("undoes an applied plan and restores a trash batch, never purges", async () => {
    const calls = [];
    let applied = [{ plan_id: "P1", title: "Tidy", state: "applied", ops: 2 }];
    const session = scripted(
      {
        ...base,
        "kb.list": { bases: [{ kb_id: "K1", name: "Projects", root: "/p", exists: true }] },
        "plan.list": () => ({ plans: applied, skipped: 0 }),
        "trash.list": { batches: [{ batch: "B1", at: "2026-12-01", reason: "dup", plan_id: null, entries: 3 }] },
        "kb.log": (p) =>
          p.cursor
            ? { events: [{ id: "E2", at: "t2", summary: "older" }], next_cursor: null }
            : { events: [{ id: "E1", at: "t1", kind: "plan.approved", data: { plan_id: "P1" }, summary: "newer" }], next_cursor: "c1" },
        "plan.undo": () => {
          applied = [];
          return { plan_id: "P1", state: "undone", counts: {} };
        },
        "trash.restore": { batch: "B1", restored: [{ original: "a", to: "a" }], skipped: 0 },
      },
      calls,
    );
    render(<App open={async () => session} env={env("#/K1/journal")} />);
    await waitFor(() => screen.getByTestId("undo-P1"));
    fireEvent.click(screen.getByTestId("more"));
    fireEvent.click(screen.getByTestId("more")); // a second click while the page loads does nothing
    await waitFor(() => expect(screen.getByTestId("history").textContent).toContain("older"));
    expect(calls.filter((c) => c.method === "kb.log" && c.params.cursor)).toHaveLength(1);
    expect(screen.getByTestId("history").querySelectorAll("li")).toHaveLength(2);
    expect(screen.getByTestId("history").textContent).toContain("Plan approved. Tidy"); // which plan it was
    fireEvent.click(screen.getByTestId("undo-P1"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("Undone: Tidy"));
    expect(calls).toContainEqual({ method: "plan.undo", params: { kb: "K1", plan_id: "P1" } });
    await waitFor(() => screen.getByTestId("no-applied"));
    fireEvent.click(screen.getByTestId("restore-B1"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("1 file restored."));
    expect(calls.some((c) => c.method === "trash.purge")).toBe(false);
  });

  it("keeps apart the trash of an undone plan, whose files went back", async () => {
    const batch = (id, plan_id, reason) => ({ batch: id, at: "2026-12-01", reason, plan_id, entries: 2 });
    const session = scripted(
      {
        ...base,
        "kb.list": { bases: [{ kb_id: "K1", name: "Projects", root: "/p", exists: true }] },
        "plan.list": { plans: [{ plan_id: "P1", title: "Tidy", state: "undone", ops: 2 }], skipped: 0 },
        "trash.list": { batches: [batch("B1", "P1", "plan"), batch("B2", "P1", "undo"), batch("B3", null, "repair")] },
        "kb.log": { events: [], next_cursor: null },
      },
      [],
    );
    render(<App open={async () => session} env={env("#/K1/journal")} />);
    await waitFor(() => screen.getByTestId("undone-batches"));
    expect(screen.getByTestId("trash").querySelectorAll("li")).toHaveLength(1);
    expect(screen.getByTestId("undone-batches").querySelectorAll("li")).toHaveLength(2);
    expect(screen.getByTestId("restore-B1")).toBeTruthy(); // still there for a file that could not go back
    expect(screen.getByTestId("no-applied")).toBeTruthy();
  });
});

describe("folder dialog", () => {
  const windows = (platform) => vi.stubGlobal("navigator", { platform, language: "en" });
  afterEach(() => vi.unstubAllGlobals());

  it("fills the path on Windows, changes nothing on cancel, and is not offered elsewhere", async () => {
    let result = { path: "C:\\Docs" };
    const call = async (method) => (method === "kb.list" ? { bases: [] } : method === "job.status" ? { state: "succeeded", result } : { job_id: "J" });
    const draw = () => render(<Bases session={{ call }} navigate={() => {}} refreshBases={() => {}} t={translator("en")} />);
    windows("Win32");
    draw();
    fireEvent.click(await waitFor(() => screen.getByTestId("pick-folder")));
    await waitFor(() => expect(screen.getByTestId("base-path").value).toBe("C:\\Docs"));
    result = { path: null };
    await waitFor(() => expect(screen.getByTestId("pick-folder").disabled).toBe(false));
    fireEvent.click(screen.getByTestId("pick-folder"));
    await waitFor(() => expect(screen.getByTestId("pick-folder").disabled).toBe(false));
    expect(screen.getByTestId("base-path").value).toBe("C:\\Docs");
    cleanup();
    windows("Linux x86_64");
    draw();
    await waitFor(() => screen.getByTestId("base-path"));
    expect(screen.queryByTestId("pick-folder")).toBe(null);
  });
});
