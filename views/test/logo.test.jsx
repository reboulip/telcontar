import { cleanup, render, screen } from "@testing-library/preact";
import { afterEach, expect, it } from "vitest";
import { Waiting } from "../shared/parts.jsx";

afterEach(cleanup);

it("lights the seven stars in turn while a base loads", () => {
  const { container } = render(<Waiting />);
  screen.getByTestId("result");
  const stars = [...container.querySelectorAll(".waiting .stars > *")]; // what view.css animates
  expect(stars.map((star) => star.style.getPropertyValue("--n").trim())).toEqual(["0", "1", "2", "3", "4", "5", "6"]);
});
