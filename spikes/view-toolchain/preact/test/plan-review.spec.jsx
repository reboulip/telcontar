// The same component tests run against both adapters (app-runtime.md, acceptance 1).
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { createTransport } from "../../shared/adapter.js";
import { moveFile } from "../../shared/tree.js";
import { PlanReview } from "../src/PlanReview.jsx";

const fixture = resolve(process.cwd(), "../../mcp-sdk-v2/fixtures/plan.json");
const plan = JSON.parse(readFileSync(fixture, "utf-8"));
const reply = (args) => ({
  plan_id: plan.plan_id,
  state: args.decision === "approve" ? "approved" : "rejected",
  excluded_op_ids: args.excluded_op_ids,
});

const adapters = {
  bridge(calls) {
    class FakeApp {
      async connect() {
        queueMicrotask(() => this.ontoolresult({ structuredContent: plan }));
      }
      async callServerTool({ name, arguments: args }) {
        calls.push({ name, ...args });
        return { structuredContent: reply(args) };
      }
    }
    return createTransport({ App: FakeApp, location: { search: "" } });
  },
  local(calls) {
    const fetch = async (url, init) => {
      if (!init) return { ok: true, json: async () => plan };
      const args = JSON.parse(init.body);
      calls.push({ url, ...args });
      return { ok: true, json: async () => reply(args) };
    };
    return createTransport({ location: { search: "?t=abc&plan=plan-sirh-001" }, fetch });
  },
};

afterEach(cleanup);

describe.each(Object.keys(adapters))("plan review, %s adapter", (kind) => {
  it("shows the plan and sends the decision with exclusions", async () => {
    const calls = [];
    render(<PlanReview transport={adapters[kind](calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("title").textContent).toContain(kind);
    expect(screen.getByTestId("summary").textContent).toContain("6 ops");
    fireEvent.click(screen.getByTestId("include-op-3"));
    await waitFor(() => expect(screen.getByTestId("include-op-3").checked).toBe(false));
    fireEvent.click(screen.getByTestId("approve"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("approved"));
    expect(calls).toHaveLength(1);
    expect(calls[0].confirm_token).toBe(plan.confirm_token);
    expect(calls[0].excluded_op_ids).toEqual(["op-3"]);
  });
});

describe("moveFile", () => {
  const tree = {
    name: "kb",
    type: "dir",
    children: [
      { name: "a", type: "dir", children: [{ name: "f", type: "file" }] },
      { name: "b", type: "dir", children: [{ name: "f", type: "file" }] },
      { name: "c", type: "dir", children: [] },
    ],
  };
  it("moves a file and refuses a collision", () => {
    expect(moveFile(tree, "a/f", "c").children[2].children).toHaveLength(1);
    expect(moveFile(tree, "a/f", "b")).toBeNull();
  });
});
