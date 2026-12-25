import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { colour, Dashboard } from "../dashboard/Dashboard.jsx";
import { folderRows, layout, wrap } from "../dashboard/treemap.js";
import { adapters } from "./adapters.js";
import status from "./fixtures/status.json";

afterEach(cleanup);

describe("treemap", () => {
  it("counts the documents directly in each folder", () => {
    const rows = folderRows(status);
    const own = Object.fromEntries(rows.map((r) => [r.key, r.own]));
    expect(own).toEqual({ ".": 0, "./": 1, a: 3, "a/b": 2, c: 3 });
    const boxes = layout(rows, 100, 100);
    expect(boxes.map((b) => b.key).sort()).toEqual(["./", "a", "a/b", "c"]);
    expect(boxes.every((b) => b.x1 > b.x0 && b.y1 > b.y0)).toBe(true);
  });

  it("draws nothing it cannot draw, and leaves empty what has no value", () => {
    const flat = { ...status, reliability: { ...status.reliability, by_folder: [] } };
    expect(layout(folderRows(flat), 100, 100).map((b) => b.key)).toEqual(["./"]);
    const empty = { ...flat, reliability: { ...flat.reliability, at_root: null } };
    expect(layout(folderRows(empty), 100, 100)).toBe(null);
    const deep = [{ key: "a/b/c/d", value: 1, documents: 1 }];
    expect(folderRows({ ...status, reliability: { ...status.reliability, by_folder: deep, at_root: null } })).toHaveLength(1);
    expect(colour(null)).toBe("#0e1116");
    expect(colour(1)).toBe("rgb(174 182 196)");
  });
});

it("sizes the boxes by the knowledge units, only when the base has some", async () => {
  const counted = structuredClone(status);
  Object.assign(counted.reliability.by_folder[0], { units: 7 });
  Object.assign(counted.reliability.by_folder[1], { units: 4 });
  Object.assign(counted.reliability.at_root, { units: 2 });
  const boxes = layout(folderRows(counted, "units"), 100, 100);
  expect(boxes.map((b) => b.key).sort()).toEqual(["./", "a", "a/b"]); // "c" gives none: no box
  render(<Dashboard transport={adapters.app("dashboard", "current", counted, [])} />);
  await waitFor(() => screen.getByTestId("map"));
  const names = () => [...screen.getByTestId("map").querySelectorAll("title")].map((e) => e.textContent);
  expect(names()).toContain("a, 5 documents, 80%");
  fireEvent.click(screen.getByRole("radio", { name: "Knowledge units" }));
  expect(names()).toEqual(expect.arrayContaining(["Not in a folder, 2 knowledge units, 60%", "a, 7 knowledge units, 80%"]));
  expect(screen.getByTestId("folders").querySelector("tbody tr").textContent).toBe("Not in a folder1260%");
  cleanup();
  render(<Dashboard transport={adapters.app("dashboard", "current", status, [])} />);
  await waitFor(() => screen.getByTestId("map"));
  expect(screen.queryByTestId("sizes")).toBe(null);
});

it("writes a long title on several lines, and cuts it only when no line is left", () => {
  expect(wrap("Comptes rendus de réunion", 100, 4)).toEqual(["Comptes", "rendus de", "réunion"]);
  expect(wrap("2026_budget-final.v2", 100, 4)).toEqual(["2026_budget-", "final.v2"]);
  expect(wrap("Anticonstitutionnellement", 100, 4).join("")).toBe("Anticonstitutionnellement");
  expect(wrap("Comptes rendus de réunion", 100, 2)).toEqual(["Comptes", "rendus de…"]);
  expect(wrap("Comptes", 30, 4)).toEqual([]);
  const long = { ...status, reliability: { ...status.reliability, at_root: null, by_folder: [
    { key: "Comptes rendus de réunion", value: 1, documents: 4 },
    { key: "Comptes rendus de réunion/Comités de pilotage", value: 1, documents: 4 },
  ] } };
  const [outer, inner] = layout(folderRows(long), 140, 300);
  expect(outer.lines).toEqual(["Comptes rendus de", "réunion"]);
  expect(inner.lines.join(" ")).toBe("Comités de pilotage");
  expect(inner.y0 - outer.y0).toBeGreaterThan(30); // below both lines
});

it("goes into a folder and back, from the map and from the table", async () => {
  const deep = structuredClone(status);
  deep.reliability.by_folder.splice(2, 0, { key: "a/b/x", value: 0.2, documents: 1 }, { key: "a/b/x/y", value: 0.2, documents: 1 });
  render(<Dashboard transport={adapters.app("dashboard", "current", deep, [])} />);
  await waitFor(() => screen.getByTestId("map"));
  const names = () => [...screen.getByTestId("map").querySelectorAll("title")].map((e) => e.textContent.split(",")[0]);
  const box = (key) => [...screen.getByTestId("map").querySelectorAll("title")].find((e) => e.textContent.startsWith(`${key},`));
  expect(names().sort()).toEqual(["Not in a folder", "a", "a/b", "c"]);
  fireEvent.click(box("c")); // it holds no folder
  expect(names()).toHaveLength(4);
  fireEvent.click(box("a/b"));
  expect(names()).toEqual(["a/b", "a/b/x", "a/b/x/y"]);
  expect(screen.getByTestId("crumbs").textContent).toBe("Projectsab");
  await waitFor(() => expect(document.activeElement.textContent).toBe("b"));
  fireEvent.click(screen.getByRole("button", { name: "Projects" }));
  expect(names()).toHaveLength(4);
  const table = () => [...screen.getByTestId("folders").querySelectorAll("tbody tr")].map((row) => row.firstChild.textContent);
  fireEvent.click(screen.getByRole("button", { name: "a" }));
  expect(table()).toEqual(["b", "b/x"]);
});

describe.each(Object.keys(adapters))("dashboard, %s adapter", (kind) => {
  it("shows the counts, the folders and the next steps", async () => {
    render(<Dashboard transport={adapters[kind]("dashboard", "current", status, [])} />);
    await waitFor(() => screen.getByTestId("title"));
    expect(screen.getByTestId("title").textContent).toBe("Projects");
    expect(screen.getByTestId("documents").textContent).toBe("9 documents");
    expect(screen.getByTestId("base-value").textContent).toBe("Whole base: 50%.");
    expect(screen.getByTestId("folders").textContent).toContain("not measured");
    expect(screen.getByTestId("folders").querySelector("tbody tr").textContent).toBe("Not in a folder160%");
    expect(screen.getByTestId("suggestions").textContent).toContain("tct analyze");
    expect(screen.queryByTestId("scan")).toBe(null); // a view in a conversation scans nothing
  });
});

it("opens the page of the app that does what a command does", async () => {
  let opened = 0;
  render(<Dashboard transport={adapters.app("dashboard", "current", status, [])} pages={{ "tct analyze": () => opened++ }} />);
  await waitFor(() => screen.getByTestId("suggestions"));
  expect(screen.getByTestId("suggestions").textContent).not.toContain("tct analyze");
  fireEvent.click(screen.getByText("Run an analysis."));
  expect(opened).toBe(1);
});

it("scans when the user asks, then shows the new status", async () => {
  let scans = 0;
  const transport = adapters.app("dashboard", "current", status, []);
  render(<Dashboard transport={transport} scan={async () => scans++} />);
  await waitFor(() => screen.getByTestId("scan"));
  fireEvent.click(screen.getByTestId("scan"));
  await waitFor(() => expect(screen.getByTestId("result").textContent).toBe("Scan done."));
  expect(scans).toBe(1);
});
