// The row of the dashboard that applies the naming convention to the whole base.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, expect, it, vi } from "vitest";
import { Naming } from "../app/Naming.jsx";
import { translator } from "../shared/i18n.js";

afterEach(cleanup);
const found = { to_rename: 42, left_aside: { not_sure: 5 } };

function show(answers, navigate = vi.fn()) {
  const calls = [];
  const call = async (method, params) => {
    calls.push([method, params]);
    if (answers[method] instanceof Error) throw answers[method];
    return answers[method];
  };
  render(<Naming session={{ call }} kb="K1" found={found} navigate={navigate} t={translator("en")} />);
  return { calls, navigate, row: screen.getByTestId("naming") };
}

it("renames, says what keeps its name, and undoes", async () => {
  const { calls, row } = show({
    "naming.apply": { plan_id: "P1", job_id: "J1", renames: 42, left_aside: { not_sure: 5 }, approval_required: false },
    "job.status": { state: "succeeded", result: { counts: { done: 41, failed: 1 } } },
    "plan.undo": { job_id: "J2" },
  });
  expect(row.textContent).toContain("42 files do not follow the naming convention");
  fireEvent.click(screen.getByText("Apply the naming convention"));
  await waitFor(() => screen.getByText("Undo"));
  expect(row.textContent).toContain("41 files renamed");
  expect(row.textContent).toContain("Keep their name: 5 not sure enough");
  fireEvent.click(screen.getByText("Undo"));
  await waitFor(() => screen.getByText("Apply the naming convention"));
  expect(calls).toContainEqual(["plan.undo", { kb: "K1", plan_id: "P1" }]);
});

it("opens the plan when it waits for the user", async () => {
  const { navigate } = show({ "naming.apply": { plan_id: "P1", job_id: null, renames: 42, left_aside: {}, approval_required: true } });
  fireEvent.click(screen.getByText("Apply the naming convention"));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith({ screen: "plans", obj: "P1" }));
});

it("says why it could not, and can be tried again", async () => {
  const { row } = show({ "naming.apply": Object.assign(new Error("a scan is running"), { code: "job_running" }) });
  fireEvent.click(screen.getByText("Apply the naming convention"));
  await waitFor(() => expect(row.querySelector(".warn")).toBeTruthy());
  expect(screen.getByText("Apply the naming convention").disabled).toBe(false);
});
