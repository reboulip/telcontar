// The documents to read by hand: open the file, say what it is, go to the next one.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { ByHand } from "../app/ByHand.jsx";
import { translator } from "../shared/i18n.js";

afterEach(cleanup);

const LIST = {
  total: 2,
  unread: 1,
  items: [
    { doc_id: "D1", path: "in/scan 1.pdf", level: "L1", reason: "no_text" },
    { doc_id: "D2", path: "in/plan.vsdx", level: "L2", reason: "weak" },
  ],
  fields: [
    { id: "title", label: null, required: true },
    { id: "type", label: null, required: true },
    { id: "summary", label: null, required: true },
    { id: "date", label: null, required: false },
    { id: "people", label: "People", required: false },
  ],
  types: [{ id: "contract", label: "Contract" }, { id: "own_type", label: null }],
};
const FIELDS = {
  D1: { title: { value: "scan 1", source: "filename" }, date: { value: "May 2026", source: "excerpt" } },
  D2: { title: { value: "Plan", source: "fulltext" }, people: { value: ["Ann", "Bob"], source: "human" } },
};

function show(answers = {}, lang = "en") {
  const calls = [];
  const all = {
    "doc.by_hand": () => LIST,
    "doc.get": ({ doc }) => ({ fields: FIELDS[doc] }),
    "doc.open": () => ({}),
    "doc.set_metadata": () => ({}),
    ...answers,
  };
  const call = async (method, params) => {
    calls.push([method, params]);
    return all[method](params);
  };
  render(<ByHand session={{ call }} kb="K1" lang={lang} t={translator(lang)} />);
  return { calls, sent: (name) => calls.filter(([method]) => method === name).map(([, params]) => params) };
}
const field = (name) => document.querySelector(`[name="${name}"]`);
const ready = (name = "title") => waitFor(() => expect(field(name).disabled).toBe(false));

describe("documents to read by hand", () => {
  it("leaves out a type that the profile has no more, instead of refusing the rest", async () => {
    const { sent } = show({ "doc.get": () => ({ fields: { type: { value: "gone", source: "migration" } } }) });
    await waitFor(() => screen.getByTestId("hand-open"));
    await ready();
    expect(field("type").value).toBe("");
    fireEvent.input(field("title"), { target: { value: "Lease" } });
    fireEvent.click(screen.getByTestId("hand-save"));
    await waitFor(() => expect(sent("doc.set_metadata").length).toBe(1));
    expect(sent("doc.set_metadata")[0].fields).toEqual({ title: { value: "Lease", source: "human" } });
  });

  it("finds again what was typed and not saved, on the same document", async () => {
    const answers = { "doc.by_hand": LIST, "doc.get": { fields: {} }, "doc.set_metadata": {} };
    const session = { call: async (method) => answers[method] };
    const open = () => render(<ByHand session={session} kb="K1" lang="en" t={translator("en")} />);
    open();
    fireEvent.click(await waitFor(() => screen.getByTestId("hand-skip")));
    await waitFor(() => expect(screen.getByTestId("hand-open").textContent).toContain("plan.vsdx"));
    await ready();
    fireEvent.input(field("summary"), { target: { value: "A long text" } });
    cleanup(); // another screen
    open();
    await waitFor(() => expect(field("summary")?.value).toBe("A long text"));
    expect(screen.getByTestId("hand-open").textContent).toContain("plan.vsdx");
    await ready();
    fireEvent.click(screen.getByTestId("hand-save"));
    await waitFor(() => screen.getByTestId("hand-end"));
    cleanup();
    open();
    await waitFor(() => expect(screen.getByTestId("hand-open").textContent).toContain("scan 1.pdf"));
  });

  it("opens the file, saves what the user sees as their word, then shows the next one", async () => {
    const { sent } = show();
    await waitFor(() => screen.getByTestId("hand-open"));
    await ready();
    expect(screen.getByTestId("hand-open").textContent).toContain("No text in it");
    fireEvent.click(screen.getByTestId("hand-open"));
    expect(sent("doc.open")).toEqual([{ kb: "K1", doc: "D1" }]);
    fireEvent.input(field("type"), { target: { value: "contract" } });
    fireEvent.input(field("summary"), { target: { value: " The lease. " } });
    fireEvent.click(screen.getByTestId("hand-save"));
    await waitFor(() => expect(screen.getByTestId("hand-open").textContent).toContain("plan.vsdx"));
    const human = (value) => ({ value, source: "human" });
    // "May 2026" cannot be shown in a date field: the user did not confirm it, so it is not sent
    expect(sent("doc.set_metadata")).toEqual([
      { kb: "K1", doc: "D1", fields: { title: human("scan 1"), type: human("contract"), summary: human("The lease.") } },
    ]);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId("hand-open")));
    await waitFor(() => expect(field("title").value).toBe("Plan")); // nothing of the first one is left
    expect(field("summary").value).toBe("");
  });

  it("keeps a list a list, skips without saving and ends", async () => {
    const { sent, calls } = show();
    await waitFor(() => screen.getByTestId("hand-skip"));
    fireEvent.click(screen.getByTestId("hand-skip"));
    await waitFor(() => expect(field("people").value).toBe("Ann, Bob"));
    fireEvent.input(field("people"), { target: { value: "Ann, Cid" } });
    fireEvent.click(screen.getByTestId("hand-save"));
    await waitFor(() => screen.getByTestId("hand-end"));
    expect(sent("doc.set_metadata").map(({ doc, fields }) => [doc, fields.people.value])).toEqual([["D2", ["Ann", "Cid"]]]);
    fireEvent.click(screen.getByTestId("hand-again"));
    await waitFor(() => screen.getByTestId("hand-open"));
    expect(calls.filter(([method]) => method === "doc.by_hand").length).toBe(2);
  });

  it("says why a file does not open or a value is not saved, and stays on the document", async () => {
    const no = (code, message) => () => Promise.reject(Object.assign(new Error(message), { code, message }));
    show({
      "doc.open": no("not_supported", "in/a.exe is a program: telcontar does not open it"),
      "doc.set_metadata": no("kb_read_only", "read-only"),
    });
    await waitFor(() => screen.getByTestId("hand-open"));
    await ready();
    fireEvent.click(screen.getByTestId("hand-open"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("in/a.exe is a program"));
    fireEvent.click(screen.getByTestId("hand-save"));
    await waitFor(() => expect(screen.getByTestId("result").textContent).toContain("kb_read_only"));
    expect(field("title").value).toBe("scan 1");
    expect(screen.getByTestId("hand-save").disabled).toBe(false);
  });

  it.each(["en", "fr", "de"])("has words for every reason and field in %s", async (lang) => {
    show({}, lang);
    await waitFor(() => screen.getByTestId("hand-open"));
    const text = document.body.textContent;
    expect(text).not.toMatch(/hand\.|no_text/);
    expect(text).toContain("People"); // the profile's own label
    expect(text).toContain("own_type"); // a type without a label keeps its id
  });

  it("says when there is nothing to read", async () => {
    show({ "doc.by_hand": () => ({ ...LIST, total: 0, items: [] }) });
    await waitFor(() => expect(screen.getByTestId("hand-end").textContent).toContain("No document"));
    expect(screen.queryByTestId("hand-again")).toBe(null);
  });
});
