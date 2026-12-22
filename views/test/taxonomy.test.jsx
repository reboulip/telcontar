import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { TaxonomyEditor } from "../taxonomy/TaxonomyEditor.jsx";
import { moveUnder, newId } from "../taxonomy/edit.js";
import { adapters } from "./adapters.js";
import data from "./fixtures/taxonomy.json";

afterEach(cleanup);

describe.each(Object.keys(adapters))("taxonomy editor, %s adapter", (kind) => {
  it("moves a category with the keyboard or by dragging, then saves the whole tree", async () => {
    const calls = [];
    render(<TaxonomyEditor transport={adapters[kind]("taxonomy", "current", data, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("count-bills").textContent).toContain("2 documents, 1");
    expect(screen.getByTestId("save").disabled).toBe(true);
    // no handle where the client passes no drag to a view
    expect(document.querySelectorAll(".grip").length > 0).toBe(!["bridge", "host"].includes(kind));

    // typing is kept at once, before the box loses the focus
    fireEvent.input(screen.getByTestId("name-bills"), { target: { value: "Factures" } });
    expect(screen.getByTestId("save").disabled).toBe(false);
    expect(document.documentElement.lang).toBe("en");
    fireEvent.change(screen.getByTestId("parent-bills"), { target: { value: "admin" } });
    expect(screen.getByTestId("category-bills").dataset.depth).toBe("1");
    const carried = { getData: () => "travel", setData() {} };
    fireEvent.drop(screen.getByTestId("category-admin"), { dataTransfer: carried });
    expect(screen.getByTestId("category-travel").dataset.depth).toBe("1");
    expect(screen.getByTestId("validate").disabled).toBe(true);

    fireEvent.click(screen.getByTestId("save"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("saved"));
    const { action, args } = calls.at(-1);
    expect([action, args.version, args.updated_at]).toEqual(["save", 2, "2026-12-12T10:00:00Z"]);
    expect(args.taxonomy.categories.map((c) => c.parent)).toEqual([null, "admin", "admin"]);
    expect(Object.keys(args.taxonomy).sort()).toEqual([
      "categories",
      "conventions",
      "physical",
      "root",
    ]);
  });
});

describe.each(Object.keys(adapters))("taxonomy intents, %s adapter", (kind) => {
  it("shows each intent, its exceptions and rules, and keeps the depth limit", async () => {
    const calls = [];
    const flat = structuredClone(data);
    flat.taxonomy.conventions.max_depth = 1; // gate G4: the model chose one level
    const bills = flat.taxonomy.categories.find((c) => c.id === "bills");
    Object.assign(bills, {
      definition: "Invoices of suppliers",
      why: "paid by the household",
      match: [{ types: ["invoice"] }, { names: ["facture"] }],
      unless: [{ when: "travel invoices", to: "travel" }],
    });
    render(<TaxonomyEditor transport={adapters[kind]("taxonomy", "current", flat, calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("depth").textContent).toContain("1\u00a0level at most");
    const intent = screen.getByTestId("intent-bills").textContent;
    expect(intent).toContain("Exception: travel invoices, to Travel");
    expect(intent).toContain("type invoice");
    expect(intent).toContain("or name with facture");
    // no nesting is offered, and a drop does nothing
    expect([...screen.getByTestId("parent-bills").options].map((o) => o.value)).toEqual([""]);
    const carried = { getData: () => "travel", setData() {} };
    fireEvent.drop(screen.getByTestId("category-admin"), { dataTransfer: carried });
    expect(screen.getByTestId("category-travel").dataset.depth).toBe("0");
    fireEvent.input(screen.getByTestId("why-bills"), { target: { value: "for the taxes" } });
    fireEvent.click(screen.getByTestId("save"));
    await waitFor(() => expect(calls.at(-1)?.action).toBe("save"));
    const saved = calls.at(-1).args.taxonomy.categories.find((c) => c.id === "bills");
    expect(saved.why).toBe("for the taxes");
  });
});

describe("taxonomy edits", () => {
  const two = [
    { id: "a", parent: null },
    { id: "b", parent: "a" },
  ];

  it("never puts a category under its own child", () => {
    expect(moveUnder(two, "a", "b")).toBe(two);
    expect(moveUnder(two, "a", "a")).toBe(two);
  });

  it("makes a free id from a name", () => {
    expect(newId(two, "Été & Co")).toBe("ete_co");
    expect(newId(two, "A")).toBe("a_2");
    expect(newId(two, "2026")).toBe("c_2026");
  });
});

describe.each(Object.keys(adapters))("taxonomy consent, %s adapter", (kind) => {
  it("says next to the button that validating puts its policy in force", async () => {
    const draft = { ...structuredClone(data), status: "draft" };
    render(<TaxonomyEditor transport={adapters[kind]("taxonomy", "current", draft, [])} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("validate-hint").textContent).toContain("without asking you");
    cleanup();
    const done = { ...structuredClone(data), status: "validated" };
    render(<TaxonomyEditor transport={adapters[kind]("taxonomy", "current", done, [])} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.queryByTestId("validate-hint")).toBeNull();
  });
});
