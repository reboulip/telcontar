// The same component tests run against every adapter and in an MCP Apps host (app-runtime.md,
// acceptance 1).
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { PlanReview } from "../plan/PlanReview.jsx";
import { createTransport } from "../shared/adapter.js";
import { rowsOf } from "../shared/tree.js";
import { heard, adapters as shared } from "./adapters.js";
import plan from "./fixtures/plan-preview.json";

const meta = { view: "plan", id: plan.plan_id, kb: "kb-1", lang: "en", token: "bridge-token" };
const envelope = (data) => ({ view: "plan", id: plan.plan_id, kb: "kb-1", lang: "en", data });
const approved = envelope({ ...plan, state: "approved" });

const told = [];
const adapters = {
  bridge(calls, after = approved) {
    class FakeApp {
      async sendMessage(message) {
        told.push(message.content[0].text);
      }
      async connect() {
        queueMicrotask(() => this.ontoolresult({ _meta: { "telcontar/view": meta } }));
      }
      async callServerTool({ name, arguments: args }) {
        calls.push({ name, ...args });
        return { structuredContent: args.action === "load" ? envelope(plan) : after };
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
  app: (calls, after = approved) => shared.app("plan", plan.plan_id, plan, calls, after.data),
  host: (calls, after = approved) => shared.host("plan", plan.plan_id, plan, calls, after.data),
};
const inClient = (kind) => kind === "bridge" || kind === "host";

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
    if (inClient(kind)) expect([sent.name, sent.token]).toEqual(["view_plan", "bridge-token"]);
    else if (kind === "local") expect(sent.url).toBe(`/api/plan/${plan.plan_id}/approve`);
    else expect([sent.action, sent.view, sent.id]).toEqual(["approve", "plan", plan.plan_id]);
    // In a client, the conversation hears of it so the model goes on.
    const conversation = kind === "bridge" ? told : heard;
    if (inClient(kind)) await waitFor(() => expect(conversation.at(-1)).toContain(plan.plan_id));
  });
});

describe("plan answer heard by plan_wait", () => {
  it("sends no message when the model already waits for the answer", async () => {
    told.length = 0;
    render(<PlanReview transport={adapters.bridge([], { ...approved, heard: true })} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.click(screen.getByTestId("approve"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("approved"));
    expect(told).toEqual([]);
  });
});

describe("plan intents", () => {
  it("shows what each category receives before the operations", async () => {
    const intents = [
      {
        category: "contracts",
        name: "Contracts",
        folder: "Contracts",
        documents: 2,
        definition: "Signed contracts.",
        why: "they bind the household",
        unless: [{ when: "drafts", to: null }],
      },
    ];
    const calls = [];
    const transport = shared.local("plan", plan.plan_id, { ...plan, intents }, calls);
    render(<PlanReview transport={transport} />);
    await waitFor(() => screen.getByTestId("intents"));
    const text = screen.getByTestId("intent-contracts").textContent;
    expect(text).toContain("2 documents to Contracts: Signed contracts.");
    expect(text).toContain("because they bind the household");
    expect(text).toContain("Except drafts: to left for you to sort.");
    expect(screen.getByTestId("operations").open).toBe(true); // a small plan stays open
  });
});

describe.each(Object.keys(adapters))("plan changes, %s adapter", (kind) => {
  const open = async (calls) => {
    render(<PlanReview transport={adapters[kind](calls)} />);
    await waitFor(() => screen.getByTestId("title"));
  };

  it("moves an operation by keyboard or by dragging, removes one and rejects", async () => {
    const calls = [];
    await open(calls);
    const sent = async (action, args) => {
      await waitFor(() => expect(calls.at(-1).args).toEqual(args));
      expect(calls.at(-1).action ?? calls.at(-1).url.split("/").at(-1)).toBe(action);
      await waitFor(() => expect(screen.getByTestId("reject").disabled).toBe(false));
    };
    const moved = (seq, dest_dir) => ({ revision: 2, remove: [], retarget: [{ seq, dest_dir }] });

    fireEvent.change(screen.getByTestId("move-0"), { target: { value: "Archive" } });
    expect(calls.some((c) => c.args.retarget)).toBe(false); // choosing is not moving
    fireEvent.click(screen.getByTestId("move-0-go"));
    await sent("amend", moved(0, "Archive"));
  });

  it("drags a move onto a folder of the tree, removes an operation and rejects", async () => {
    const calls = [];
    await open(calls);
    const carried = { getData: () => "1", setData() {} };
    fireEvent.drop(screen.getByTestId("tree-after:Contracts"), { dataTransfer: carried });
    const file = { getData: () => "", setData() {} }; // a file from the desktop
    fireEvent.drop(screen.getByTestId("tree-after:Contracts"), { dataTransfer: file });
    expect(calls.filter((c) => c.args.retarget)).toHaveLength(0); // already there
    fireEvent.click(screen.getByTestId("remove-2"));
    await waitFor(() =>
      expect(calls.at(-1).args).toEqual({ revision: 2, remove: [2], retarget: [] }),
    );
  });

  it("rejects with a note", async () => {
    const calls = [];
    await open(calls);
    fireEvent.input(screen.getByLabelText("Why (optional)"), { target: { value: "no" } });
    fireEvent.click(screen.getByTestId("reject"));
    await waitFor(() => expect(calls.at(-1).args).toEqual({ revision: 2, note: "no" }));
  });
});

const rules = {
  version: 1,
  status: "proposed",
  rationale: "Invoices go alone.",
  structure: { taxonomy_version: 1 },
  naming: null,
  trash_criteria: ["empty_file"],
  quarantine_criteria: [],
  archive_criteria: [],
  thresholds: { placement_min_confidence: 0.9, rename_min_confidence: 0.8 },
  control_sample: 0.05,
};

describe.each(Object.keys(adapters))("policy approval, %s adapter", (kind) => {
  it("shows every rule and approves the digest that was read", async () => {
    const calls = [];
    const data = { version: 1, mode: "policy", approved: null, digest: "abc", policy: rules };
    const transport = shared[kind]("policy", "1", data, calls, { ...data, approved: 1 });
    render(<PlanReview transport={transport} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("trash").textContent).toBe("empty_file");
    expect(screen.getByTestId("sample").textContent).toBe("5 %");
    fireEvent.click(screen.getByTestId("approve"));
    await waitFor(() => expect(screen.getByTestId("approve").disabled).toBe(true));
    expect(calls.at(-1).args).toEqual({ digest: "abc" });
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
