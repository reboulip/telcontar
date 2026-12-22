import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { BundleCompare } from "../bundle/BundleCompare.jsx";
import { adapters } from "./adapters.js";
import data from "./fixtures/bundle.json";

afterEach(cleanup);

describe.each(Object.keys(adapters))("bundle comparison, %s adapter", (kind) => {
  const open = async (calls) => {
    render(<BundleCompare transport={adapters[kind]("bundle", "B1", data, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
  };

  it("says what replaces an old version when a role is changed", async () => {
    const calls = [];
    await open(calls);
    fireEvent.change(screen.getByTestId("role-D2"), { target: { value: "canonical" } });
    expect(screen.getByTestId("save").disabled).toBe(true); // two documents to read
    fireEvent.change(screen.getByTestId("role-D2"), { target: { value: "superseded" } });
    fireEvent.click(screen.getByTestId("validate"));
    await waitFor(() => expect(calls.at(-1).action).toBe("save"));
    expect(calls.at(-1).args).toEqual({
      members: [
        { doc: "D1", role: "canonical", why: "" },
        { doc: "D2", role: "superseded", why: "first draft" },
      ],
      relations: [{ type: "SUPERSEDES", from: "D1", to: "D2" }],
      status: "validated",
    });
  });

  it("vouches for the text it showed: the content ids go back with a validation", async () => {
    const calls = [];
    const shown = { ...data, members: data.members.map((m) => ({ ...m, content_id: `C-${m.doc_id}` })) };
    render(<BundleCompare transport={adapters[kind]("bundle", "B1", shown, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.click(screen.getByTestId("validate"));
    await waitFor(() => expect(calls.at(-1).action).toBe("save"));
    expect(calls.at(-1).args.members.map((m) => m.content_id)).toEqual(["C-D1", "C-D2"]);
  });

  it("settles a contradiction only with a choice and a reason", async () => {
    const calls = [];
    await open(calls);
    const settle = () => screen.getByTestId("settle-K1|K2");
    fireEvent.click(screen.getByTestId("pick-K2"));
    expect(settle().disabled).toBe(true);
    fireEvent.input(screen.getByTestId("why-K1|K2"), { target: { value: "signed later" } });
    fireEvent.click(settle());
    await waitFor(() => expect(calls.at(-1).action).toBe("resolve"));
    expect(calls.at(-1).args).toEqual({
      id: "K1|K2",
      outcome: "winner",
      winner: "K2",
      justification: "signed later",
    });
  });

  it("offers a settled bundle only what would change the decision", async () => {
    render(<BundleCompare transport={adapters.app("bundle", "B1", { ...data, status: "validated" }, [])} />);
    await waitFor(() => screen.getByTestId("validate"));
    expect(screen.getByTestId("validate").hidden).toBe(true);
    expect(screen.getByTestId("reject").hidden).toBe(false);
    fireEvent.change(screen.getByTestId("role-D2"), { target: { value: "complementary" } });
    expect(screen.getByTestId("validate").hidden).toBe(false);
  });

  it("does not let anyone validate a text it cannot show", async () => {
    const hidden = { ...data, text_withheld: true, synthesis: "" };
    render(<BundleCompare transport={adapters[kind]("bundle", "B1", hidden, [])} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("validate").disabled).toBe(true);
    expect(screen.getByTestId("reject").disabled).toBe(false);
  });
});

describe("contradictions that do not matter", () => {
  it("are counted in one line, not shown", async () => {
    const shown = { ...data, others: 2 };
    render(<BundleCompare transport={adapters[Object.keys(adapters)[0]]("bundle", "B1", shown, [])} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("others").textContent).toBe(
      "2 other contradictions do not change which document to read.",
    );
  });
});
