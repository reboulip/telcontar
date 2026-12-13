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
});
