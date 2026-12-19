// The app page: its session, its first run, its screens, and the views it opens as the user.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App, parseRoute, routeOf } from "../app/App.jsx";
import { SCREENS } from "../app/screens.js";
import { openSession } from "../app/session.js";
import { PlanReview } from "../plan/PlanReview.jsx";
import { appTransport } from "../shared/adapter.js";
import plan from "./fixtures/plan-preview.json";

afterEach(cleanup);

const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });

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
    expect(SCREENS.map((s) => s.id)).toEqual(["bases", "dashboard", "plans", "taxonomy", "reviews", "journal", "settings"]);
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
    "kb.list": () => ({ bases: [{ kb_id: "K1", name: "Projects", root: "/p", exists: true, open: false }] }),
    "kb.open": () => ({ kb_id: "K1" }),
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
  it("asks the language at the first run and saves it", async () => {
    const calls = [];
    render(<App open={async () => fakeSession(null, calls)} env={env("")} />);
    await waitFor(() => screen.getByTestId("first-run"));
    fireEvent.click(screen.getByText("Français"));
    await waitFor(() => screen.getByTestId("nav-plans"));
    expect(calls).toContainEqual({ method: "settings.save", params: { language: "fr" } });
    expect(screen.getByTestId("nav-plans").textContent).toBe("Plans");
    expect(screen.getByTestId("nav-settings").textContent).toBe("Réglages");
  });

  it("needs a base for a base's screens", async () => {
    render(<App open={async () => fakeSession("en", [])} env={env("#/-/plans")} />);
    await waitFor(() => screen.getByTestId("no-base"));
    expect(screen.getByTestId("nav-plans").disabled).toBe(true);
    expect(screen.getByTestId("nav-settings").disabled).toBe(false);
  });

  it("opens the base, lists the plans and opens one in the plan view", async () => {
    const calls = [];
    const where = env("#/K1/plans");
    render(<App open={async () => fakeSession("en", calls)} env={where} />);
    await waitFor(() => screen.getByTestId("plans"));
    expect(calls).toContainEqual({ method: "kb.open", params: { path: "K1" } });
    expect(screen.getByText("Proposed policy, version 2")).toBeTruthy();
    fireEvent.click(screen.getByText("Tidy: previewed, 3 operations"));
    expect(where.location.hash).toBe(`#/K1/plans/${plan.plan_id}`);
    await waitFor(() => screen.getByTestId("title"));
    expect(calls).toContainEqual({ method: "view.load", params: { kb: "K1", view: "plan", id: plan.plan_id } });
    fireEvent.click(screen.getByTestId("back"));
    await waitFor(() => screen.getByTestId("plans"));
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
