import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { BatchReview } from "../review/BatchReview.jsx";
import { createTransport } from "../shared/adapter.js";
import { adapters, heard } from "./adapters.js";
import bundles from "./fixtures/bundles.json";
import worth from "./fixtures/capitalise.json";
import data from "./fixtures/review.json";

afterEach(cleanup);

// The list as the server gives it back once these decisions are saved.
const settled = (of, values) => ({
  ...of,
  rows: of.rows.map((row) => ({ ...row, decided: values[row.doc_id] ?? row.decided })),
});

describe.each(Object.keys(adapters))("batch review, %s adapter", (kind) => {
  const open = async (calls, after) => {
    render(<BatchReview transport={adapters[kind]("review", "run-1", data, calls, after)} />);
    await waitFor(() => screen.getByTestId("title"));
  };

  it("accepts the ticked proposals with one button", async () => {
    const calls = [];
    await open(calls, settled(data, { D2: "bills" }));
    // the ones with a proposal come first: one click settles them
    expect(screen.getAllByTestId(/^row-/).map((row) => row.dataset.testid)).toEqual(["row-D2", "row-D1"]);
    expect(screen.getByTestId("accept").disabled).toBe(true);
    expect(screen.getByTestId("change-D2").value).toBe("bills"); // the proposal is chosen already
    expect(screen.getByTestId("select-D1").disabled).toBe(true); // nothing to accept yet
    fireEvent.click(screen.getByTestId("all"));
    expect(screen.getByTestId("accept").textContent).toBe("Confirm 1 placement");
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("1 decision saved."));
    // the row without a proposal cannot be accepted
    expect(calls.at(-1).args.decisions).toEqual([{ doc_id: "D2", action: "accept", value: "bills" }]);
  });

  it("saves nothing before the button, whatever the gesture on a row", async () => {
    const calls = [];
    await open(calls, settled(data, { D1: "travel", D2: "travel" }));
    const decided = () => calls.filter((c) => c.action === "decide");
    const order = () => screen.getAllByTestId(/^row-/).map((row) => row.dataset.testid);
    const before = order();
    fireEvent.click(screen.getByTestId("select-D2")); // accept the proposal
    expect(screen.getByTestId("select-D2").checked).toBe(true);
    fireEvent.change(screen.getByTestId("change-D1"), { target: { value: "travel" } }); // pick a folder
    expect(screen.getByTestId("select-D1").checked).toBe(true);
    fireEvent.change(screen.getByTestId("change-D2"), { target: { value: "travel" } }); // another one
    expect([order(), decided()]).toEqual([before, []]);
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(decided().length).toBe(1));
    expect(calls.at(-1).args.decisions).toEqual([
      { doc_id: "D1", action: "change", value: "travel" },
      { doc_id: "D2", action: "change", value: "travel" },
    ]);
  });

  it("says what the server did not save", async () => {
    await open([]); // the answer still has the row undecided
    fireEvent.click(screen.getByTestId("all"));
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("1 decision was not saved"));
  });
});

describe("the conversation", () => {
  it("hears of the saved decisions, once", async () => {
    heard.length = 0;
    const after = settled(data, { D2: "bills" });
    render(<BatchReview transport={adapters.host("review", "run-1", data, [], after)} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.click(screen.getByTestId("all"));
    expect(heard).toEqual([]);
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(heard.length).toBe(1));
    expect(heard[0]).toContain("1 document goes");
  });
});

describe("a list that changes under the hand", () => {
  it("stays as it was from the first gesture to the save", async () => {
    let push;
    const envelope = (of) => ({ view: "review", id: "run-1", kb: "kb-1", lang: "en", data: of });
    const transport = { load: async () => envelope(data), onData: (cb) => ((push = cb), () => {}), act: null, tell: null };
    render(<BatchReview transport={transport} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.click(screen.getByTestId("select-D2"));
    push(envelope({ ...data, rows: [] }));
    await new Promise((done) => setTimeout(done, 20));
    expect(screen.getAllByTestId(/^row-/).length).toBe(2);
    fireEvent.click(screen.getByTestId("select-D2")); // nothing ticked: the new list shows
    await waitFor(() => expect(screen.queryAllByTestId(/^row-/).length).toBe(0));
  });
});

describe("a long list", () => {
  it("shows its first rows, and the group's tick still takes them all", async () => {
    const calls = [];
    const rows = Array.from({ length: 20 }, (_, i) => ({ ...data.rows[1], doc_id: `L${i}`, path: `inbox/${i}.pdf` }));
    render(<BatchReview transport={adapters.app("review", "run-1", { ...data, rows }, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getAllByTestId(/^row-/).length).toBe(8);
    fireEvent.click(screen.getByTestId("all"));
    expect(screen.getByTestId("accept").textContent).toContain("20");
    fireEvent.click(screen.getByText("Show 12 more"));
    expect(screen.getAllByTestId(/^row-/).length).toBe(20);
    expect(screen.getByTestId("select-L19").checked).toBe(true);
    // one folder for the whole group, hidden rows included, still without saving
    fireEvent.change(screen.getByTestId("change-group-bills"), { target: { value: "travel" } });
    expect(screen.getByTestId("change-L19").value).toBe("travel");
    expect(calls.some((c) => c.action === "decide")).toBe(false);
  });
});

describe("what telcontar filed by itself", () => {
  it("is apart from what waits, and can still be changed", async () => {
    const calls = [];
    const rows = [data.rows[0], { ...data.rows[1], sure: true }];
    render(<BatchReview transport={adapters.app("review", "run-1", { ...data, rows }, calls)} />);
    await waitFor(() => screen.getByTestId("filed"));
    expect(screen.getByTestId("summary").textContent).toContain("1 document");
    expect(screen.queryByTestId("row-D2")).toBe(null);
    expect(screen.getByTestId("all").disabled).toBe(true); // what waits has no proposal
    expect(screen.getByTestId("accept").disabled).toBe(true);
    const fold = screen.getByTestId("filed");
    fold.open = true;
    fireEvent(fold, new Event("toggle"));
    await waitFor(() => screen.getByTestId("row-D2"));
    fireEvent.change(screen.getByTestId("change-D2"), { target: { value: "travel" } });
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(calls.at(-1).args.decisions).toEqual([{ doc_id: "D2", action: "change", value: "travel" }]));
  });
});

describe("a view opened by a result with nothing to show", () => {
  it("says so instead of waiting for ever", async () => {
    class FakeApp {
      async connect() {
        queueMicrotask(() => this.ontoolresult({ isError: true }));
      }
    }
    const transport = createTransport({ page: "review", App: FakeApp, location: { search: "" } });
    render(<BatchReview transport={transport} />);
    await waitFor(() =>
      expect(screen.getByTestId("result").textContent).toContain("nothing to review"),
    );
  });
});

describe.each(Object.keys(adapters))("capitalisation, %s adapter", (kind) => {
  it("shows the reason and the guard, and records another disposition", async () => {
    const calls = [];
    render(<BatchReview transport={adapters[kind]("review", "current", worth, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    const row = screen.getByTestId("row-D1").textContent;
    expect(row).toContain("Context only: archive");
    expect(row).toContain("Holds a decision still in force");
    expect(row).toContain("A draft of the meeting notes.");
    fireEvent.change(screen.getByTestId("change-D1"), { target: { value: "useful" } });
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(calls.at(-1).action).toBe("decide"));
    expect(calls.at(-1).args.decisions).toEqual([
      { doc_id: "D1", action: "change", value: "useful" },
    ]);
  });

  it("sends with accept the value that was on screen", async () => {
    const calls = [];
    render(<BatchReview transport={adapters[kind]("review", "current", worth, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.click(screen.getByTestId("all"));
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(calls.at(-1).action).toBe("decide"));
    const shown = worth.rows.filter((row) => !row.decided && row.proposal);
    expect(calls.at(-1).args.decisions).toEqual(
      shown.map((row) => ({ doc_id: row.doc_id, action: "accept", value: row.proposal.value })),
    );
  });
});

describe.each(Object.keys(adapters))("bundles, %s adapter", (kind) => {
  it("comes with the sure bundles checked and validates them in one gesture", async () => {
    const calls = [];
    render(<BatchReview transport={adapters[kind]("bundles", "current", bundles, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("title").textContent).toBe("Documents that go together");
    expect(screen.getByTestId("select-B1").checked).toBe(true);
    expect(screen.getByTestId("select-B2").checked).toBe(false);
    const row = screen.getByTestId("row-B1").textContent;
    expect(screen.getByText("Sure cases")).toBeTruthy();
    expect(row).toContain("Copy: copies/spec-v3.docx");
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(calls.at(-1).action).toBe("decide"));
    expect(calls.at(-1).args.decisions).toEqual([{ doc_id: "B1", action: "accept", value: "validated" }]);
  });

  it("rejects one bundle", async () => {
    const calls = [];
    render(<BatchReview transport={adapters[kind]("bundles", "current", bundles, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.change(screen.getByTestId("change-B2"), { target: { value: "rejected" } });
    fireEvent.click(screen.getByTestId("select-B1")); // the sure one was ticked
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(calls.at(-1).action).toBe("decide"));
    expect(calls.at(-1).args.decisions).toEqual([
      { doc_id: "B2", action: "change", value: "rejected" },
    ]);
  });
});

describe.each(Object.keys(adapters))("identity sheet, %s adapter", (kind) => {
  const row = (name, text, more) => ({ name, text, decided: null, comment: "", ...more });
  const sheet = { kind: "sheet", rows: [row("purpose", "## Purpose\nRun it."), row("careful", "Things.")] };
  const open = async (after, calls = []) => {
    render(<BatchReview transport={adapters[kind]("sheet", "current", sheet, calls, after)} />);
    await waitFor(() => screen.getByTestId("section-purpose"));
    return calls;
  };

  it("accepts one section as it is written, and all of them at once", async () => {
    const after = { ...sheet, rows: [{ ...sheet.rows[0], decided: "confirmed" }, sheet.rows[1]] };
    const calls = await open(after);
    screen.getByText("What to be careful with"); // a text with no heading gets one
    screen.getByText("Accept the 2 parts");
    fireEvent.click(screen.getByTestId("accept-purpose"));
    await waitFor(() => screen.getByText("Accepted (1)"));
    expect(calls.at(-1).action).toBe("decide");
    expect(calls.at(-1).args).toEqual({ decisions: [{ name: "purpose", text: "## Purpose\nRun it.", comment: "" }] });
    expect(screen.queryByTestId("accept-all")).toBe(null); // one left: its own button does it
    expect(screen.getByTestId("result").textContent).toBe("Accepted.");
  });

  it("sends what is vague, and keeps the words when the text changed since", async () => {
    const after = { ...sheet, rows: [sheet.rows[0], { ...sheet.rows[1], text: "Other things." }] };
    const calls = await open(after);
    fireEvent.click(screen.getByTestId("comment-careful"));
    expect(screen.getByTestId("send").disabled).toBe(true);
    expect(screen.queryByTestId("accept-all")).toBe(null);
    fireEvent.input(screen.getByTestId("comment"), { target: { value: "Which things?" } });
    fireEvent.click(screen.getByTestId("send"));
    await waitFor(() => screen.getByText("The text changed since: read it again."));
    expect(calls.at(-1).args).toEqual({ decisions: [{ name: "careful", text: "Things.", comment: "Which things?" }] });
    expect(screen.getByTestId("comment").value).toBe("Which things?");
    expect(screen.getByTestId("accept-purpose").disabled).toBe(true); // it would close the box, and lose the words
  });

  it("asks to write again rather than say that all is accepted", async () => {
    heard.length = 0;
    const rows = [{ ...sheet.rows[0], decided: "confirmed" }, { ...sheet.rows[1], decided: "commented", comment: "Which?" }];
    await open({ ...sheet, rows });
    fireEvent.click(screen.getByTestId("accept-purpose"));
    await waitFor(() => screen.getByText("Accepted (1)"));
    expect(heard).toEqual([]);
  });
});

it("finds the ticks of the bundles again after a comparison", async () => {
  const row = (id) => ({ doc_id: id, path: `${id}.txt`, title: id, alternatives: [], decided: null, seen: `S-${id}`, proposal: { value: "validated", label: "validated", confidence: 0.9, stage: "sure" } });
  const list = { kind: "bundles", total: 2, rows: [row("B1"), row("B2")], options: [{ value: "validated", label: "validated" }, { value: "rejected", label: "rejected" }] };
  const [kept, calls] = [{}, []];
  const show = () => render(<BatchReview transport={adapters.app("bundles", "current", list, calls)} kept={kept} />);
  show();
  await waitFor(() => screen.getByTestId("select-B1"));
  fireEvent.click(screen.getByTestId("select-B1"));
  cleanup();
  show();
  await waitFor(() => screen.getByTestId("select-B1"));
  expect([screen.getByTestId("select-B1").checked, screen.getByTestId("select-B2").checked]).toEqual([false, true]);
  fireEvent.click(screen.getByTestId("accept"));
  await waitFor(() => expect(calls.at(-1).action).toBe("decide"));
  expect(calls.at(-1).args.decisions).toEqual([{ doc_id: "B2", action: "accept", value: "validated", seen: "S-B2" }]);
});
