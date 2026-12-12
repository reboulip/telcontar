// The same component tests run against both adapters (app-runtime.md, acceptance 1).
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { PlanReview } from "../plan/PlanReview.jsx";
import { createTransport } from "../shared/adapter.js";
import { rowsOf } from "../shared/tree.js";
import plan from "./fixtures/plan-preview.json";

const meta = { view: "plan", id: plan.plan_id, kb: "kb-1", lang: "en", token: "bridge-token" };
const envelope = (data) => ({ view: "plan", id: plan.plan_id, kb: "kb-1", lang: "en", data });
const approved = envelope({ ...plan, state: "approved" });

const adapters = {
  bridge(calls) {
    class FakeApp {
      async connect() {
        queueMicrotask(() => this.ontoolresult({ _meta: { "telcontar/view": meta } }));
      }
      async callServerTool({ name, arguments: args }) {
        calls.push({ name, ...args });
        return { structuredContent: args.action === "load" ? envelope(plan) : approved };
      }
    }
    return createTransport({ page: "plan", App: FakeApp, location: { search: "" } });
  },
  local(calls) {
    const fetch = async (url, init) => {
      expect(init.headers["X-Tct-Token"]).toBe("link-token");
      if (!init.method) return { ok: true, json: async () => envelope(plan) };
      calls.push({ url, ...JSON.parse(init.body) });
      return { ok: true, json: async () => approved };
    };
    const location = { search: "?t=link-token", pathname: `/ui/plan/${plan.plan_id}` };
    return createTransport({ page: "plan", location, fetch });
  },
};

afterEach(cleanup);

describe.each(Object.keys(adapters))("plan review, %s adapter", (kind) => {
  it("shows the plan and approves it with the confirm token", async () => {
    const calls = [];
    render(<PlanReview transport={adapters[kind](calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("summary").textContent).toContain("3 operations");
    expect(screen.getByTestId("tree-after").textContent).toContain("Contracts");
    expect(screen.getByTestId("tree-after").textContent).not.toContain(".tct");
    fireEvent.click(screen.getByTestId("approve"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("approved"));
    expect(screen.getByTestId("approve").disabled).toBe(true);
    const sent = calls.at(-1);
    expect(sent.args.confirm_token).toBe("token-1");
    if (kind === "bridge") expect([sent.name, sent.token]).toEqual(["view_plan", "bridge-token"]);
    else expect(sent.url).toBe(`/api/plan/${plan.plan_id}/approve`);
  });
});

describe("rowsOf", () => {
  it("lists folders before files, depth first", () => {
    expect(rowsOf(["z.txt", "a/b.txt"]).map((r) => [r.path, r.depth, r.dir])).toEqual([
      ["a", 0, true],
      ["a/b.txt", 1, false],
      ["z.txt", 0, false],
    ]);
  });
});
