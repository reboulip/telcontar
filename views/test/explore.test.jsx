import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, expect, it, vi } from "vitest";
import { Explore } from "../app/Explore.jsx";
import { appTransport } from "../shared/adapter.js";
import { translator } from "../shared/i18n.js";

vi.mock("../subgraph/draw.js", () => ({ drawGraph: () => () => {} })); // no canvas here
afterEach(cleanup);

// The seeds Python makes: base64url of ["A"], and of a folder whose id is its name, "Études".
const A = "WyJBIl0";
const FOLDER = "WyJcdTAwYzl0dWRlcyJd";

it("finds a name whatever its accents, then goes from neighbour to neighbour and back", async () => {
  const nodes = [
    { id: "A", label: "Concept", properties: { name: "Comité" } },
    { id: "Études", label: "Folder", properties: { name: "Études" } },
  ];
  const calls = [];
  const call = async (method, params) => {
    calls.push({ method, ...params });
    if (method === "graph.names")
      return { names: [{ seed: A, label: "Concept", name: "Comité", aliases: ["COPIL"] }, { seed: "x", label: "Person", name: "Ann", aliases: [] }], truncated: false };
    const seeds = [params.id === A ? "A" : "Études"];
    const opened = params.action && { pref_label: "Comité", definition: "It decides." };
    return { view: "subgraph", id: params.id, kb: "K1", lang: "en", data: { nodes, relations: [], seeds, truncated: false }, opened };
  };
  const session = { call, view: (view, id, kb) => appTransport({ view, id, kb, call }) };
  render(<Explore session={session} kb="K1" t={translator("en")} />);
  await waitFor(() => screen.getByTestId("search"));
  for (const typed of ["comite", "copil"]) {
    fireEvent.input(screen.getByTestId("search"), { target: { value: typed } });
    expect(screen.getByTestId("names").textContent).toBe("ComitéConcept");
  }
  fireEvent.click(screen.getByTestId("names").querySelector("button"));
  await waitFor(() => screen.getByText("It decides.")); // the middle says what it is
  fireEvent.click(screen.getByTestId("node-Études"));
  await waitFor(() => expect(screen.getByTestId("title").textContent).toBe("Études"));
  expect(calls.some((c) => c.id === FOLDER)).toBe(true);
  await waitFor(() => screen.getByTestId("node-A"));
  fireEvent.click(screen.getByTestId("node-A")); // been there: the way gets shorter
  await waitFor(() => expect(screen.getByTestId("title").textContent).toBe("Comité"));
  expect(screen.getByRole("navigation").querySelectorAll("button").length).toBe(1);
});
