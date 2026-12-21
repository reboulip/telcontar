// The dialogue screen: a turn's events read with a cursor, the views a turn opens, the questions
// the user answers, and a turn that cannot start.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Dialogue, TIMING, routeOfView } from "../app/Dialogue.jsx";
import { appTransport } from "../shared/adapter.js";
import { translator } from "../shared/i18n.js";

afterEach(cleanup);
beforeEach(() => {
  TIMING.poll = 1;
});

// A scripted daemon: each job.status poll advances one step of the turn.
function daemon(steps, calls, { refuse } = {}) {
  const events = [];
  let polled = 0;
  const answers = {
    "runtime.chat": (p) => {
      if (refuse) throw Object.assign(new Error("busy"), { code: refuse });
      return { job_id: `J${calls.filter((c) => c.method === "runtime.chat").length}`, chat_id: p.chat_id || "C1" };
    },
    "job.status": (p) => {
      const step = steps[polled];
      polled += 1;
      if (step?.events) events.push(...step.events.map((e) => ({ ...e, job_id: p.job_id, seq: events.length })));
      return step?.done ? { state: "succeeded", result: step.done } : { state: "running" };
    },
    "runtime.chat_events": (p) => ({ events: events.filter((e) => e.seq >= p.since), next: events.length }),
    "runtime.answer": (p) => ({ request_id: p.request_id, action: p.action }),
  };
  const call = async (method, params = {}) => {
    calls.push({ method, params });
    return answers[method](params);
  };
  return { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
}

const report = (text, more = {}) => ({ text, tools: [], requests: 2, total_tokens: 120, stopped: "done", price_usd: null, ...more });

function draw(session, navigate = () => {}, route = { kb: "K1", screen: "dialogue", obj: "" }) {
  render(<Dialogue session={session} kb="K1" navigate={navigate} t={translator("en")} route={route} />);
}

describe("dialogue", () => {
  it("streams a turn, shows its tools and views, and goes on with the same chat", async () => {
    const calls = [];
    const moves = [];
    const session = daemon(
      [
        { events: [{ type: "runtime.chat.tool", tool: "kb_status" }, { type: "runtime.chat.text", delta: "The base " }] },
        { events: [{ type: "runtime.chat.text", delta: "holds 8 documents." }, { type: "runtime.chat.view", view: "plan", id: "P1" }] },
        { done: report("The base holds 8 documents.", { price_usd: 0.01 }) },
        { done: report("Two duplicates.") },
      ],
      calls,
    );
    draw(session, (where) => moves.push(where));
    fireEvent.change(screen.getByTestId("journey"), { target: { value: "check" } });
    fireEvent.input(screen.getByTestId("text"), { target: { value: "How is the base?" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => screen.getByTestId("usage"));
    expect(screen.getByTestId("turn-model").textContent).toContain("The base holds 8 documents.");
    expect(screen.getByTestId("tools").textContent).toBe("Tools used: kb_status");
    expect(screen.getByTestId("usage").textContent).toContain("About 0.01 USD");
    expect(calls[0]).toEqual({ method: "runtime.chat", params: { kb: "K1", text: "How is the base?", prompt: "check" } });
    fireEvent.click(screen.getByTestId("open-plan"));
    expect(moves).toEqual([{ screen: "plans", obj: "P1" }]);

    fireEvent.input(screen.getByTestId("text"), { target: { value: "And the duplicates?" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => expect(screen.getAllByTestId("turn-model")).toHaveLength(2));
    await waitFor(() => expect(screen.getAllByTestId("turn-model")[1].textContent).toContain("Two duplicates."));
    const second = calls.filter((c) => c.method === "runtime.chat")[1].params;
    expect(second).toEqual({ kb: "K1", text: "And the duplicates?", chat_id: "C1" }); // the chat goes on
    const polls = calls.filter((c) => c.method === "runtime.chat_events").map((c) => c.params.since);
    expect(polls.at(-1)).toBeGreaterThanOrEqual(4); // the cursor carries over
  });

  it("asks the user a server's question and sends their answer", async () => {
    const calls = [];
    const schema = { type: "object", properties: { approve: { type: "boolean", default: true, title: "Approve" } } };
    const steps = [
      { events: [{ type: "runtime.chat.ask", request_id: "R1", message: "Apply plan P1 (revision 2)?", schema }] },
      {},
      {},
      { done: report("Applied.") },
    ];
    draw(daemon(steps, calls));
    fireEvent.input(screen.getByTestId("text"), { target: { value: "Tidy the duplicates" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => screen.getByTestId("ask"));
    expect(screen.getByTestId("ask").textContent).toContain("Apply plan P1 (revision 2)?");
    expect(screen.getByRole("status").textContent).toBe("telcontar asks you: Apply plan P1 (revision 2)?");
    expect(screen.getByRole("checkbox").checked).toBe(true); // the server's default
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(screen.queryByTestId("ask")).toBe(null));
    expect(calls).toContainEqual({ method: "runtime.answer", params: { request_id: "R1", action: "accept", content: { approve: true } } });
    await waitFor(() => expect(screen.getByTestId("turn-model").textContent).toContain("Applied."));
  });

  it("starts from the journey the route names, and ignores one it does not know", async () => {
    const calls = [];
    draw(daemon([{ done: report("Here is the base.") }], calls), undefined, { kb: "K1", screen: "dialogue", obj: "discover" });
    expect(screen.getByTestId("journey").value).toBe("discover");
    fireEvent.input(screen.getByTestId("text"), { target: { value: "Go" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => screen.getByTestId("usage"));
    expect(calls[0].params.prompt).toBe("discover");
    cleanup();
    draw(daemon([], []), undefined, { kb: "K1", screen: "dialogue", obj: "nope" });
    expect(screen.getByTestId("journey").value).toBe("");
  });

  it("follows a new journey in the address of the screen that is open", async () => {
    const route = { kb: "K1", screen: "dialogue", obj: "discover" };
    const session = daemon([], []);
    const props = { session, kb: "K1", navigate: () => {}, t: translator("en") };
    const { rerender } = render(<Dialogue {...props} route={route} />);
    expect(screen.getByTestId("journey").value).toBe("discover");
    rerender(<Dialogue {...props} route={{ ...route, obj: "ventilate" }} />);
    await waitFor(() => expect(screen.getByTestId("journey").value).toBe("ventilate"));
  });

  it("says why a turn cannot start", async () => {
    draw(daemon([], [], { refuse: "job_running" }));
    fireEvent.input(screen.getByTestId("text"), { target: { value: "Hello" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("A turn is running on this base: wait for it to end."));
  });

  it("maps each view a turn opens to its screen, the subgraph to this one", () => {
    expect(routeOfView("policy", "3")).toEqual({ screen: "plans", obj: "policy-3" });
    expect(routeOfView("bundle", "B1")).toEqual({ screen: "reviews", obj: "bundle-B1" });
    expect(routeOfView("dashboard", "current")).toEqual({ screen: "dashboard", obj: "" });
    expect(routeOfView("bundles", "current")).toEqual({ screen: "reviews", obj: "bundles-current" });
    expect(routeOfView("subgraph", "D1")).toBe(null);
  });
});
