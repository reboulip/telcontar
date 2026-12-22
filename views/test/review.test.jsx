import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { BatchReview } from "../review/BatchReview.jsx";
import { createTransport } from "../shared/adapter.js";
import { adapters } from "./adapters.js";
import bundles from "./fixtures/bundles.json";
import worth from "./fixtures/capitalise.json";
import data from "./fixtures/review.json";

afterEach(cleanup);

describe.each(Object.keys(adapters))("batch review, %s adapter", (kind) => {
  const open = async (calls) => {
    render(<BatchReview transport={adapters[kind]("review", "run-1", data, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
  };

  it("accepts the selected proposals", async () => {
    const calls = [];
    await open(calls);
    // the ones with a proposal come first: one click settles them
    expect(screen.getAllByTestId(/^row-/).map((row) => row.dataset.testid)).toEqual(["row-D2", "row-D1"]);
    expect(screen.getByTestId("accept").disabled).toBe(true);
    fireEvent.click(screen.getByTestId("all"));
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("1 decision saved"));
    // the row without a proposal cannot be accepted
    expect(calls.at(-1).args.decisions).toEqual([{ doc_id: "D2", action: "accept" }]);
  });

  it("files one row under another category from the keyboard", async () => {
    const calls = [];
    await open(calls);
    fireEvent.change(screen.getByTestId("change-D1"), { target: { value: "travel" } });
    expect(calls.some((c) => c.action === "decide")).toBe(false);
    fireEvent.click(screen.getByTestId("change-D1-go"));
    await waitFor(() => expect(calls.at(-1).action).toBe("decide"));
    expect(calls.at(-1).args.decisions).toEqual([
      { doc_id: "D1", action: "change", value: "travel" },
    ]);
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
    fireEvent.click(screen.getByTestId("all")); // takes what waits, not the rest
    expect(screen.getByTestId("accept").disabled).toBe(true);
    const fold = screen.getByTestId("filed");
    fold.open = true;
    fireEvent(fold, new Event("toggle"));
    await waitFor(() => screen.getByTestId("row-D2"));
    fireEvent.change(screen.getByTestId("change-D2"), { target: { value: "travel" } });
    fireEvent.click(screen.getByTestId("change-D2-go"));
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
    fireEvent.click(screen.getByTestId("change-D1-go"));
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
    expect(calls.at(-1).args.decisions).toEqual([{ doc_id: "B1", action: "accept" }]);
  });

  it("rejects one bundle", async () => {
    const calls = [];
    render(<BatchReview transport={adapters[kind]("bundles", "current", bundles, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.change(screen.getByTestId("change-B2"), { target: { value: "rejected" } });
    fireEvent.click(screen.getByTestId("change-B2-go"));
    await waitFor(() => expect(calls.at(-1).action).toBe("decide"));
    expect(calls.at(-1).args.decisions).toEqual([
      { doc_id: "B2", action: "change", value: "rejected" },
    ]);
  });
});
