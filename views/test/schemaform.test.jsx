import { cleanup, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { SchemaForm } from "../shared/SchemaForm.jsx";

afterEach(cleanup);

const schema = {
  type: "object",
  properties: {
    tags: { title: "Tags", type: "array", items: { type: "string" } },
    pick: { title: "Pick", anyOf: [{ type: "string" }, { type: "integer" }] },
  },
};
const words = { add: "Add", remove: "Remove", none: "None" };

describe("schema form", () => {
  it("names the fields that have no visible label", () => {
    render(<SchemaForm schema={schema} value={{ tags: ["a", "b"], pick: 3 }} onChange={() => {}} words={words} />);
    expect(screen.getByLabelText("Tags 1").value).toBe("a");
    expect(screen.getByLabelText("Tags 2").value).toBe("b");
    expect(screen.getByLabelText("Pick", { selector: "select" })).toBeTruthy();
    expect(screen.getAllByLabelText("Pick")).toHaveLength(2); // the choice and its field
  });
});
