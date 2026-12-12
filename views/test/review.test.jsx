import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { BatchReview } from "../review/BatchReview.jsx";
import { createTransport } from "../shared/adapter.js";
import { adapters } from "./adapters.js";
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
    expect(screen.getByTestId("accept").disabled).toBe(true);
    fireEvent.click(screen.getByTestId("all"));
    fireEvent.click(screen.getByTestId("accept"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("1 recorded"));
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
      expect(screen.getByTestId("result").textContent).toContain("Nothing to review"),
    );
  });
});
