// The line of the dashboard that says what the health check found new.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Health, forgetHealth } from "../app/Health.jsx";
import { translator } from "../shared/i18n.js";

afterEach(cleanup);

function show(answers, more = {}) {
  const calls = [];
  const session = {
    call: async (method, params) => {
      calls.push(method);
      const answer = answers[method];
      if (answer instanceof Error) throw answer;
      return typeof answer === "function" ? answer(params) : answer;
    },
  };
  const navigate = vi.fn();
  const props = { session, kb: "K1", jobs: [], ready: true, named: false, navigate, t: translator("en"), ...more };
  return { calls, navigate, props, ...render(<Health {...props} />) };
}
const line = () => screen.getByTestId("health").textContent;

describe("the health line", () => {
  it("says what is new, leads there, and then does not say it again", async () => {
    const { calls, navigate, props, rerender } = show({ "kb.check_new": { new: { duplicates: 3, long_paths: 1 } } });
    await waitFor(() => expect(line()).toContain("3 duplicates"));
    expect(line()).toContain("1 path too long");
    fireEvent.click(screen.getByText("3 duplicates"));
    expect(navigate).toHaveBeenCalledWith({ screen: "reviews" });
    rerender(<Health key="again" {...props} />); // another screen and back
    await waitFor(() => expect(line()).toContain("1 path too long"));
    expect(line()).not.toContain("duplicates");
    expect(calls).toEqual(["kb.check_new"]);
    forgetHealth(props.session, "K1"); // a scan ended
    rerender(<Health key="scan" {...props} />);
    await waitFor(() => expect(calls.length).toBe(2));
  });

  it("stays empty when nothing is new, when the check fails, and until the page is ready", async () => {
    const quiet = show({ "kb.check_new": { new: {} } });
    await waitFor(() => expect(quiet.calls.length).toBe(1));
    expect(line()).toBe("");
    cleanup();
    const failed = show({ "kb.check_new": new Error("no") });
    await waitFor(() => expect(failed.calls.length).toBe(1));
    expect(line()).toBe("");
    cleanup();
    expect(show({}, { ready: false }).calls).toEqual([]);
  });

  it("waits for the scan that runs, and names two findings at most", async () => {
    const found = { duplicates: 1, open_contradictions: 1, outside_plan: 2, nonconforming_names: 4, long_paths: 1 };
    const { calls, navigate } = show(
      { "job.status": { state: "succeeded", result: {} }, "kb.check_new": { new: found } },
      { jobs: [{ kind: "scan", job_id: "J1" }], named: true },
    );
    await waitFor(() => expect(line()).toContain("2 more points")); // the names have their own row
    expect(calls).toEqual(["job.status", "kb.check_new"]);
    fireEvent.click(screen.getByText("2 more points"));
    expect(navigate).toHaveBeenCalledWith({ screen: "dialogue", obj: "check" });
  });
});
