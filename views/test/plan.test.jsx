// The same component tests run against every adapter and in an MCP Apps host (app-runtime.md,
// acceptance 1).
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { FOLLOW, PlanReview } from "../plan/PlanReview.jsx";
import { targetsOf } from "../plan/targets.js";
import { createTransport } from "../shared/adapter.js";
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
    expect(screen.getByTestId("summary").textContent).toMatch(/^This plan .*moves 2 documents/);
    expect(screen.getByTestId("tree-after").textContent).toContain("Contracts");
    expect(screen.getByTestId("tree-after").textContent).not.toContain(".tct");
    fireEvent.click(screen.getByTestId("approve"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("Approved"));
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

it("follows an approved plan until it is applied, then leaves nothing to decide", async () => {
  FOLLOW.ms = 1;
  // the engine compares an applied plan with the disk again: its sources are gone
  const gone = plan.changes.map((c) => ({ ...c, from: null, to: null, outcome: "failed", reason: "source_missing" }));
  const checks = [{ code: "source_missing", level: "error", seq: 0, path: "D1", detail: "" }];
  const applied = { ...approved, data: { ...approved.data, state: "applied", changes: gone, checks } };
  let sent = false;
  const transport = {
    load: async () => (sent ? applied : envelope(plan)),
    act: async () => ((sent = true), approved),
    onData: () => () => {},
    tell: async () => {},
  };
  render(<PlanReview transport={transport} />);
  await waitFor(() => screen.getByTestId("approve"));
  fireEvent.click(screen.getByTestId("approve"));
  await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("The plan is applied. The journal can undo it."));
  expect(screen.queryByTestId("reject")).toBe(null);
  expect(screen.getByTestId("tree-after").textContent).toContain("Contracts"); // what the user approved
  expect(screen.getByTestId("checks").textContent).toBe("");

  cleanup(); // opened again later: what was done, not a false alarm
  render(<PlanReview transport={{ ...transport, load: async () => applied }} />);
  await waitFor(() => screen.getByTestId("title"));
  expect(screen.getByTestId("summary").textContent).toMatch(/^This plan /);
  expect(screen.queryByTestId("tree-after:failed")).toBe(null);
});

it("takes an applied plan back, in the app only", async () => {
  let state = "applied";
  const transport = { kind: "app", load: async () => envelope({ ...plan, state }), onData: () => () => {}, tell: async () => {} };
  render(<PlanReview transport={transport} />);
  await waitFor(() => screen.getByTestId("title"));
  expect(screen.queryByTestId("undo")).toBe(null); // a conversation cannot undo

  cleanup();
  let answer = async () => Promise.reject(Object.assign(new Error("busy"), { code: "job_running" }));
  render(<PlanReview transport={transport} undo={() => answer()} />);
  await waitFor(() => screen.getByTestId("undo"));
  fireEvent.click(screen.getByTestId("undo"));
  await waitFor(() => expect(screen.getByTestId("result").textContent).not.toBe("Applied")); // the refusal shows
  expect(screen.getByTestId("undo").disabled).toBe(false);
  answer = async () => (state = "undone");
  fireEvent.click(screen.getByTestId("undo"));
  await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("Undone"));
  expect(screen.queryByTestId("undo")).toBe(null);
});

it("asks nothing more about a rejected plan, which can still be approved", async () => {
  const checks = [
    { code: "policy_deviation", level: "warning", seq: 0, path: "", detail: "naming" },
    { code: "emptied_folder", level: "warning", seq: null, path: "Drafts", detail: "" },
  ];
  render(<PlanReview transport={shared.local("plan", plan.plan_id, { ...plan, rejected: true, checks }, [])} />);
  await waitFor(() => screen.getByTestId("title"));
  expect(screen.getByTestId("state").textContent).toBe("Rejected");
  expect(screen.getByTestId("checks").textContent).toContain("Drafts");
  expect(screen.getByTestId("checks").textContent).not.toContain("rules you approved");
  expect(screen.queryByTestId("reject")).toBe(null);
  expect(screen.getByTestId("approve").disabled).toBe(false);
});

describe("plan answer heard by plan_wait", () => {
  it("sends no message when the model already waits for the answer", async () => {
    told.length = 0;
    render(<PlanReview transport={adapters.bridge([], { ...approved, heard: true })} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.click(screen.getByTestId("approve"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("Approved"));
    expect(told).toEqual([]);
  });
});

describe("plan intents", () => {
  it("shows with each folder what it receives and why", async () => {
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
    await waitFor(() => screen.getByTestId("title"));
    const target = screen.getByTestId("tree-after:Contracts");
    expect(target.textContent).toContain("Signed contracts.");
    expect(target.textContent).toContain("Why: they bind the household");
    expect(target.textContent).toContain("Exception: drafts, you decide.");
    expect(target.querySelector("details").open).toBe(true); // a small plan stays open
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
    expect(screen.getByTestId("trash").textContent).toBe("empty files");
    expect(screen.getByTestId("sample").textContent).toContain("5%");
    fireEvent.click(screen.getByTestId("approve"));
    await waitFor(() => expect(screen.getByTestId("approve").disabled).toBe(true));
    expect(calls.at(-1).args).toEqual({ digest: "abc" });
  });
});

it("shows names before and after, renames on approval, then says what is left", async () => {
  const policy = { ...rules, structure: null, naming: { pattern: "{date} {title}" } };
  const examples = [{ path: "in/scan 1.pdf", name: "2025-03-01 Lease.pdf", confidence: 0.9 }];
  const data = { version: 1, approved: null, digest: "abc", policy, examples, to_rename: 12, left_aside: { not_sure: 3 } };
  const after = { ...data, approved: 1, examples: [], to_rename: 0, left_aside: {} };
  const then = { renames: 12, least_sure: [{ path: "in/a.pdf", name: "2024 Note.pdf" }], left_aside: { not_sure: 3 }, job_id: "J1", approval_required: false };
  const wrap = (body, more) => ({ view: "policy", id: "1", kb: "K", lang: "en", data: body, ...more });
  const sent = [];
  const told = [];
  let reload;
  const transport = {
    load: async () => wrap(data),
    act: async (...args) => (sent.push(args), wrap(after, { then })),
    onData: (cb) => ((reload = cb), () => {}),
    tell: async (text) => told.push(text),
  };
  render(<PlanReview transport={transport} />);
  await waitFor(() => expect(screen.getByTestId("examples").textContent).toBe("scan 1.pdf → 2025-03-01 Lease.pdf"));
  expect(screen.getByTestId("aside").textContent).toBe("3 not sure enough");
  expect(screen.getByTestId("approve").textContent).toBe("Approve and rename 12 files");
  fireEvent.click(screen.getByTestId("approve"));
  await waitFor(() => expect(screen.getByTestId("least_sure").textContent).toBe("a.pdf → 2024 Note.pdf"));
  expect(sent).toEqual([["rename", { digest: "abc" }]]);
  expect(screen.getByTestId("result").textContent).toContain("12 files are being renamed");
  expect(told[0]).toContain("J1");
  await act(async () => reload(wrap(after))); // the page reloads every 30 s: the names to check stay
  expect(screen.getByTestId("least_sure").textContent).toBe("a.pdf → 2024 Note.pdf");
});

it("shows a naming convention approved alone, without the filing rules it does not have", async () => {
  const policy = { ...rules, structure: null, naming: { pattern: "{date} {title}" } };
  const data = { version: 1, mode: "policy", approved: null, digest: "abc", policy };
  render(<PlanReview transport={shared[Object.keys(adapters)[0]]("policy", "1", data, [], data)} />);
  await waitFor(() => screen.getByTestId("naming"));
  expect(screen.getByTestId("naming").textContent).toBe("{date} {title}");
  expect(screen.queryByTestId("taxonomy")).toBe(null);
});

describe("targetsOf", () => {
  it("puts one row per document under the place it goes to, what leaves the folders first", () => {
    const move = { seq: 1, op: "move", doc_id: "D1", from: "a.txt", to: "Contracts/a.txt", outcome: "ok" };
    const changes = [
      { seq: 0, op: "mkdir", to: "Contracts", outcome: "ok" },
      move,
      { seq: 2, op: "set_category", doc_id: "D1", from: "Contracts/a.txt", to: null, outcome: "ok" },
      { ...move, seq: 3, doc_id: "D2", to: "Contracts/a (2).txt", outcome: "suffixed" },
      { seq: 4, op: "trash", doc_id: "D3", from: "b.txt", to: ".tct/bin/P/b.txt", outcome: "ok" },
      { seq: 5, op: "move", doc_id: "D4", from: "c.txt", to: null, outcome: "skipped" },
    ];
    const found = targetsOf(changes, [{ folder: "Contracts", why: "w" }], ["Archive", "Contracts"]);
    expect(found.map((t) => [t.key, t.rows.map((r) => r.seqs)])).toEqual([
      [":trash", [[4]]],
      ["Contracts", [[1, 2], [3]]],
      ["Archive", []],
      [":unchanged", [[5]]],
    ]);
    expect(found[1].intent.why).toBe("w");
    expect(found[1].made).toBe(0);
  });

  it("shows a document moved and renamed once, with its first and last names", () => {
    const changes = [
      { seq: 0, op: "move", doc_id: "D1", from: "in/scan.txt", to: "Contracts/scan.txt", outcome: "ok" },
      { seq: 1, op: "set_category", doc_id: "D1", from: "Contracts/scan.txt", to: null, outcome: "ok" },
      { seq: 2, op: "rename", doc_id: "D1", from: "Contracts/scan.txt", to: "Contracts/Lease.txt", outcome: "ok" },
    ];
    const [{ rows }] = targetsOf(changes, [], []);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ op: "move", from: "in/scan.txt", to: "Contracts/Lease.txt", seqs: [0, 1, 2], renamed: true });

    const alone = (first, last) => targetsOf([{ ...changes[0], outcome: first }, { ...changes[2], outcome: last }], [], []);
    const kinds = (targets) => targets.map((target) => [target.kind, target.rows.map((row) => row.op)]);
    expect(kinds(alone("skipped", "ok"))).toEqual([["folder", ["rename"]], ["unchanged", ["move"]]]); // a rename that runs shows
    expect(kinds(alone("ok", "skipped"))).toEqual([["folder", ["move"]], ["unchanged", ["rename"]]]); // one that does not, does not
  });
});

describe("where the decision of a long plan is", () => {
  const long = { ...plan, changes: Array.from({ length: 60 }, (_, seq) => ({ ...plan.changes.find((c) => c.op === "move"), seq })) };
  const approveComesFirst = async (kind, data) => {
    render(<PlanReview transport={shared[kind]("plan", "P1", data, [])} />);
    await waitFor(() => screen.getByTestId("approve"));
    const order = screen.getByTestId("approve").compareDocumentPosition(screen.getByTestId("tree-after"));
    return Boolean(order & Node.DOCUMENT_POSITION_FOLLOWING);
  };

  it("is above the detail in a conversation", async () => {
    expect(await approveComesFirst("bridge", long)).toBe(true);
  });
  it("is under it in the app, where it stays in view", async () => {
    expect(await approveComesFirst("app", long)).toBe(false);
  });
  it("is under it for a short plan", async () => {
    expect(await approveComesFirst("bridge", plan)).toBe(false);
  });
});

describe("a plan that follows the approved rules", () => {
  const shown = async (approval) => {
    render(<PlanReview transport={shared.app("plan", "P1", { ...plan, approval }, [])} />);
    await waitFor(() => screen.getByTestId("approve"));
    return screen.queryByTestId("follows-rules") !== null;
  };

  it("says so, and only then", async () => {
    expect(await shown({ mode: "policy", required: false })).toBe(true);
    cleanup();
    expect(await shown({ mode: "policy", required: true })).toBe(false);
    cleanup();
    expect(await shown({ mode: "never", required: false })).toBe(false);
  });
});
