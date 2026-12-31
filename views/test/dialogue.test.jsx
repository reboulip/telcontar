// The dialogue screen: a turn's events read with a cursor, the views a turn opens, the questions
// the user answers, and a turn that cannot start.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Dialogue, TIMING, routeOfView, viewOfLink } from "../app/Dialogue.jsx";
import { talkOf } from "../app/talk.js";
import { appTransport } from "../shared/adapter.js";
import { translator } from "../shared/i18n.js";

afterEach(cleanup);
beforeEach(() => {
  TIMING.poll = 1;
});

// A scripted daemon: each job.status poll advances one step of the turn.
function daemon(steps, calls, { refuse, past = [], kept = {} } = {}) {
  const events = [];
  let polled = 0;
  const answers = {
    "runtime.chat": (p) => {
      if (refuse) throw Object.assign(new Error("busy"), { code: refuse });
      return { job_id: `J${calls.filter((c) => c.method === "runtime.chat").length}`, chat_id: p.chat_id || "C1", said: p.text || "Discover the knowledge base" };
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
    if (method === "runtime.chats") return { chats: past };
    if (method === "runtime.chat_get") return kept[params.chat_id];
    calls.push({ method, params });
    return answers[method](params);
  };
  return { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
}

const report = (text, more = {}) => ({ text, tools: [], requests: 2, total_tokens: 120, stopped: "done", price_usd: null, ...more });

function draw(session, navigate = () => {}, route = { kb: "K1", screen: "dialogue", obj: "" }) {
  render(<Dialogue session={session} kb="K1" navigate={navigate} t={translator("en")} route={route} />);
}

const at = (obj) => ({ kb: "K1", screen: "dialogue", obj });

// The screen with an address that moves, as in the app.
function drawMoving(session, obj = "") {
  const props = { session, kb: "K1", t: translator("en") };
  const moves = [];
  const navigate = (to) => {
    moves.push(to.obj);
    view.rerender(<Dialogue {...props} navigate={navigate} route={at(to.obj)} />);
  };
  const view = render(<Dialogue {...props} navigate={navigate} route={at(obj)} />);
  return { moves, navigate };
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
    expect(moves).toEqual([{ screen: "dialogue", obj: "C1" }, { screen: "plans", obj: "P1" }]);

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

  it("starts a journey with no text, but asks for the question of 'Ask'", async () => {
    const calls = [];
    draw(daemon([{ done: report("Here is the base.") }], calls), undefined, { kb: "K1", screen: "dialogue", obj: "ask" });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Write your question first."));
    expect(document.activeElement).toBe(screen.getByTestId("text"));
    expect(calls).toEqual([]);
    fireEvent.change(screen.getByTestId("journey"), { target: { value: "" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("Write your request"));
    fireEvent.change(screen.getByTestId("journey"), { target: { value: "discover" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => screen.getByTestId("usage"));
    expect(calls[0]).toEqual({ method: "runtime.chat", params: { kb: "K1", prompt: "discover" } });
    expect(screen.getByTestId("turn-user").textContent).toBe("Discover the knowledge base");
  });

  it("sends with Ctrl+Enter or Cmd+Enter; Enter keeps its new line", async () => {
    const calls = [];
    draw(daemon([{ done: report("One.") }, { done: report("Two.") }], calls));
    const box = screen.getByTestId("text");
    fireEvent.input(box, { target: { value: "First" } });
    expect(fireEvent.keyDown(box, { key: "Enter" })).toBe(true); // not prevented: the browser adds the line
    expect(calls).toEqual([]);
    fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
    await waitFor(() => screen.getByTestId("usage"));
    await waitFor(() => expect(box.closest("fieldset").disabled).toBe(false));
    fireEvent.input(box, { target: { value: "Second" } });
    fireEvent.keyDown(box, { key: "Enter", metaKey: true });
    await waitFor(() => expect(screen.getAllByTestId("usage")).toHaveLength(2));
    expect(calls.filter((c) => c.method === "runtime.chat").map((c) => c.params.text)).toEqual(["First", "Second"]);
    expect(screen.getByTestId("say").textContent).toContain("Ctrl+Enter sends");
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

  it("comes back to the conversation, its running turn and what a decision left to say", async () => {
    const calls = [];
    const kept = {
      C1: {
        turns: [{ user: "Sort it", text: "Here is a draft.", tools: ["taxonomy_save"], views: [{ view: "taxonomy", id: "current" }], stopped: "done", total_tokens: 90 }],
        running: { job_id: "J7", text: "And now?" },
      },
    };
    const steps = [{ events: [{ type: "runtime.chat.text", delta: "Go" }] }, { done: report("Going on.") }];
    const session = daemon(steps, calls, { kept });
    talkOf(session, "K1").chat = "C1";
    talkOf(session, "K1").draft = { chat: "C1", text: "I approved the plan." };
    draw(session, undefined, at("C1"));
    await waitFor(() => expect(screen.getAllByTestId("turn-model")).toHaveLength(2));
    await waitFor(() => expect(screen.getAllByTestId("turn-model")[1].textContent).toContain("Going on."));
    expect(screen.getAllByTestId("turn-user").map((e) => e.textContent)).toEqual(["Sort it", "And now?"]);
    screen.getByTestId("open-taxonomy");
    expect(screen.getByTestId("text").value).toBe("I approved the plan."); // written, not sent
    expect(calls.some((c) => c.method === "runtime.chat")).toBe(false);
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => expect(calls.find((c) => c.method === "runtime.chat")?.params.chat_id).toBe("C1"));
  });

  it("lists the past conversations and opens one", async () => {
    const past = [{ chat_id: "C9", title: "Where is the contract?", updated_at: "2026-12-20T10:00:00Z" }];
    const kept = { C9: { turns: [{ user: "Where is the contract?", text: "There.", tools: [], views: [], stopped: "failed", total_tokens: 1 }], running: null } };
    const { moves } = drawMoving(daemon([], [], { past, kept }));
    await waitFor(() => screen.getByTestId("past"));
    fireEvent.click(screen.getByText("Where is the contract?"));
    await waitFor(() => expect(screen.getByTestId("turn-model").textContent).toContain("There."));
    expect(screen.getByTestId("turn-model").textContent).toContain("The answer was stopped"); // how it ended
    fireEvent.click(screen.getByTestId("new-chat"));
    await waitFor(() => screen.getByTestId("past"));
    expect(moves).toEqual(["C9", ""]);
  });

  it("gives a new conversation its address, and leaves its running turn for the list", async () => {
    const calls = [];
    const ask = { type: "runtime.chat.ask", request_id: "R1", message: "Apply?", schema: { type: "object", properties: {} } };
    const past = [
      { chat_id: "C1", title: "Slow", updated_at: "2026-12-20T10:00:00Z", running: true },
      { chat_id: "C9", title: "Other", updated_at: "2026-12-20T10:00:00Z" },
    ];
    const kept = { C9: { turns: [{ user: "Other", text: "There.", tools: [], views: [], stopped: "done", total_tokens: 1 }], running: null } };
    const session = daemon([{ events: [ask, { type: "runtime.chat.text", delta: "Slow answer" }] }], calls, { past, kept });
    const { moves } = drawMoving(session);
    fireEvent.input(screen.getByTestId("text"), { target: { value: "Slow" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => screen.getByTestId("ask"));
    expect(moves).toEqual(["C1"]);
    expect(screen.getAllByTestId("turn-user")).toHaveLength(1); // the address did not start it again
    fireEvent.click(screen.getByTestId("to-chats")); // works while the turn runs
    await waitFor(() => screen.getByTestId("past"));
    expect(screen.queryByTestId("ask")).toBe(null);
    expect(screen.getByTestId("past").textContent).toContain("Answering now");
    fireEvent.click(screen.getByText("Other"));
    await waitFor(() => expect(screen.getByTestId("turn-model").textContent).toContain("There."));
    await new Promise((done) => setTimeout(done, 20)); // the poll on its way comes back
    const polls = calls.length;
    await new Promise((done) => setTimeout(done, 20));
    expect(calls).toHaveLength(polls); // the one left behind is no longer followed here
    fireEvent.input(screen.getByTestId("text"), { target: { value: "Go on" } });
    fireEvent.submit(screen.getByTestId("say"));
    await waitFor(() => expect(calls.filter((c) => c.method === "runtime.chat")).toHaveLength(2));
    expect(calls.findLast((c) => c.method === "runtime.chat").params.chat_id).toBe("C9");
  });

  it("keeps what a decision left to say for its conversation", async () => {
    const session = daemon([], [], { kept: { C1: { turns: [], running: null }, C9: { turns: [], running: null } } });
    Object.assign(talkOf(session, "K1"), { chat: "C1", draft: { chat: "C1", text: "I approved the plan." } });
    const { navigate } = drawMoving(session);
    expect(screen.getByTestId("text").value).toBe("");
    navigate({ obj: "C9" });
    await waitFor(() => expect(talkOf(session, "K1").chat).toBe("C9"));
    navigate({ obj: "" });
    navigate({ obj: "C9" }); // coming back to another conversation does not give it the message
    await waitFor(() => screen.getByTestId("to-chats"));
    expect(screen.getByTestId("text").value).toBe("");
    navigate({ obj: "C1" });
    await waitFor(() => expect(screen.getByTestId("text").value).toBe("I approved the plan."));
  });

  it("opens the views the model links to, and no other address", async () => {
    const moves = [];
    const said = "**Draft**: [your browser](http://127.0.0.1:5930/ui/taxonomy/current?t=eyJ.x_-9E=). See [this](https://evil.example/?q=x).";
    draw(daemon([{ done: report(said) }], []), (where) => moves.push(where));
    fireEvent.input(screen.getByTestId("text"), { target: { value: "Go" } });
    fireEvent.submit(screen.getByTestId("say"));
    fireEvent.click(await waitFor(() => screen.getByText("your browser")));
    expect(moves.at(-1)).toEqual({ screen: "taxonomy", obj: "" });
    const turn = screen.getByTestId("turn-model");
    expect(turn.textContent).not.toContain("127.0.0.1");
    expect(turn.textContent).toContain("this (https://evil.example/?q=x)");
    expect(turn.querySelectorAll("a")).toHaveLength(0);
    expect(viewOfLink("http://127.0.0.1.evil.example/ui/plan/P1")).toBe(null);
    expect(viewOfLink("http://127.0.0.1:1/ui/nope/P1")).toBe(null);
    const cited = viewOfLink("file:///base/a%23b/é.txt"); // a cited document: its record, not the file
    expect(cited.view).toBe("subgraph");
    expect(JSON.parse(atob(cited.id.replace(/-/g, "+").replace(/_/g, "/")))).toEqual(["file:///base/a%23b/%C3%A9.txt"]);
  });

  it("maps each view a turn opens to its screen, the subgraph to this one", () => {
    expect(routeOfView("policy", "3")).toEqual({ screen: "plans", obj: "policy-3" });
    expect(routeOfView("bundle", "B1")).toEqual({ screen: "reviews", obj: "bundle-B1" });
    expect(routeOfView("dashboard", "current")).toEqual({ screen: "dashboard", obj: "" });
    expect(routeOfView("bundles", "current")).toEqual({ screen: "reviews", obj: "bundles-current" });
    expect(routeOfView("subgraph", "D1")).toBe(null);
    expect(routeOfView("profile", "draft")).toEqual({ screen: "settings", obj: "profile" });
  });
});

describe("a rate limit", () => {
  it("says that telcontar waits, and the user can stop the turn", async () => {
    const calls = [];
    let state = { state: "running", waiting: 40 };
    const session = daemon([], calls);
    const { call } = session;
    session.call = async (method, params) => {
      if (method === "job.cancel") state = { state: "cancelled" };
      return method === "job.status" || method === "job.cancel" ? state : call(method, params);
    };
    draw(session);
    fireEvent.input(screen.getByTestId("text"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByTestId("send"));
    await waitFor(() => expect(screen.getByTestId("working").textContent).toContain("40 seconds"));
    fireEvent.click(screen.getByTestId("stop"));
    await waitFor(() => expect(screen.queryByTestId("working")).toBeNull());
    expect(screen.getByTestId("turns").textContent).toContain("stopped before its end");
  });
});
