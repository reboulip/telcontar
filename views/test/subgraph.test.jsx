import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { Subgraph } from "../subgraph/Subgraph.jsx";
import { adapters } from "./adapters.js";
import data from "./fixtures/subgraph.json";

afterEach(cleanup);

// A transport whose read actions answer with what they opened, as view.act does.
function opening(calls) {
  const envelope = { view: "subgraph", id: data.seed, kb: "kb-1", lang: "en", data };
  const opened = {
    doc: { path: "plans/plan.docx", fields: { title: { value: "The plan", source: "fulltext" } } },
    text: { fragments: [{ fragment_id: "C1#0", text: "We leave in May." }] },
  };
  return {
    kind: "local",
    load: async () => envelope,
    onData: () => () => {},
    act: async (action, args) => {
      calls.push({ action, args });
      return { ...envelope, data: {}, opened: opened[action] };
    },
    tell: () => {},
  };
}

describe.each(Object.keys(adapters))("subgraph, %s adapter", (kind) => {
  it("does not draw again when a poll brings the same graph", async () => {
    let push = () => {};
    const envelope = { view: "subgraph", id: data.seed, kb: "kb-1", lang: "en", data };
    const transport = {
      kind: "local",
      load: async () => envelope,
      onData: (cb) => {
        push = cb;
        return () => {};
      },
      act: async () => envelope,
      tell: () => {},
    };
    const drawn = [];
    const draw = (container, nodes) => {
      drawn.push(nodes);
      return () => {};
    };
    render(<Subgraph transport={transport} draw={draw} />);
    await waitFor(() => expect(drawn.length).toBe(1));
    push(structuredClone(envelope));
    push(structuredClone(envelope));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(drawn.length).toBe(1);
  });

  it("opens a node with what the latest poll knows, not what the last redraw knew", async () => {
    let push = () => {};
    const envelope = { view: "subgraph", id: data.seed, kb: "kb-1", lang: "en", data };
    const transport = {
      kind: "local",
      load: async () => envelope,
      onData: (cb) => {
        push = cb;
        return () => {};
      },
      act: async () => envelope,
      tell: () => {},
    };
    let open = () => {};
    const draw = (container, nodes, relations, seeds, onOpen) => {
      open = onOpen;
      return () => {};
    };
    render(<Subgraph transport={transport} draw={draw} />);
    await waitFor(() => expect(typeof open).toBe("function"));
    const later = structuredClone(envelope);
    later.data.nodes[2].properties.confidence = "0.9"; // not part of the drawn shape
    push(later);
    await waitFor(() => screen.getByTestId("node-K1"));
    open("K1");
    await waitFor(() => screen.getByTestId("panel"));
    expect(screen.getByTestId("panel").textContent).toContain("0.9");
  });

  it("lists what the answer cites and draws it", async () => {
    const drawn = [];
    const draw = (container, nodes, relations, seeds) => {
      drawn.push({ nodes, relations, seeds });
      return () => {};
    };
    render(<Subgraph transport={adapters[kind]("subgraph", data.seed, data, [])} draw={draw} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("node-D1").textContent).toBe("Document: The plan");
    expect(screen.getByTestId("node-K1").textContent).toBe("Statement: We go in May");
    await waitFor(() => expect(drawn.length).toBe(1));
    expect(drawn[0].nodes.map((n) => n.id)).toEqual(["D1", "C1#0", "K1"]);
    expect([...drawn[0].seeds]).toEqual(["D1"]);
  });
});

describe("opening from the list", () => {
  it("opens a document's record and a passage's text", async () => {
    const calls = [];
    render(<Subgraph transport={opening(calls)} />);
    await waitFor(() => screen.getByTestId("title"));
    fireEvent.click(screen.getByTestId("node-D1"));
    await waitFor(() => expect(screen.getByTestId("panel").textContent).toContain("plans/plan.docx"));
    expect(calls.at(-1)).toEqual({ action: "doc", args: { doc: "D1" } });
    fireEvent.click(screen.getByTestId("node-C1#0"));
    await waitFor(() => screen.getByTestId("passage"));
    expect(calls.at(-1)).toEqual({ action: "text", args: { doc: "D1", fragments: ["C1#0"] } });
    fireEvent.click(screen.getByTestId("node-K1")); // its own properties: nothing to ask
    await waitFor(() => expect(screen.getByTestId("panel").textContent).toContain("We go in May"));
    expect(calls.length).toBe(2);
  });
});
