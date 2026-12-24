// The analysis in the dashboard: the estimate, the user's agreement, the progress, the report; a job
// goes on without the screen and is found again.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Analysis, TIMING } from "../app/Analysis.jsx";
import { talkOf } from "../app/talk.js";
import { translator } from "../shared/i18n.js";

afterEach(cleanup);
beforeEach(() => {
  TIMING.pause = 1;
});

const ACTIVE = { active: true, has_key: true };
const PREPARED = {
  worklist_id: "wl-1", items: 8, counts: { blocked: 2, current: 1, skipped: 0, failed: 0 },
  estimate: { runtime_tokens: 107000, runtime_price_usd: 0.1234 },
};
const REPORT = { stopped: "done", items: 8, failed: 0, remaining: 0, total_tokens: 98000, price_usd: 0.11 };

// `jobs`: job id -> its successive states; the last one stays.
function daemon(jobs, { providers = [ACTIVE], running = [], fail = {} } = {}) {
  const calls = [];
  const call = async (method, params = {}) => {
    calls.push({ method, params });
    if (fail[method]) throw Object.assign(new Error("no"), { code: fail[method] });
    if (method === "kb.status") return { jobs: running };
    if (method === "runtime.providers") return { providers };
    if (method === "kb.analyze") return { job_id: "P1" };
    if (method === "runtime.serve") return { job_id: "S1" };
    if (method === "job.cancel") return {};
    const states = jobs[params.job_id];
    return states.length > 1 ? states.shift() : states[0];
  };
  return { call, calls, sent: (method) => calls.filter((c) => c.method === method).map((c) => c.params) };
}
const ended = (result) => ({ state: "succeeded", result });
const going = (done, total) => ({ state: "running", progress: { done, total } });

function draw(session, props = {}) {
  const seen = { moves: [], reloads: 0 };
  render(
    <Analysis session={session} kb="K1" lang="en" asked navigate={(to) => seen.moves.push(to)} reload={() => seen.reloads++} t={translator("en")} {...props} />,
  );
  return seen;
}
const press = async (name) => fireEvent.click(await waitFor(() => screen.getByTestId(`analysis-${name}`)));

describe("analysis", () => {
  it("shows the estimate, sends nothing before the user agrees, then follows and reports", async () => {
    const session = daemon({ P1: [ended(PREPARED)], S1: [going(3, 8), going(3, 8), ended(REPORT)] });
    const seen = draw(session);
    fireEvent.click(await waitFor(() => screen.getByTestId("depth-L3")));
    await press("prepare");
    await waitFor(() => screen.getByTestId("analysis-cost"));
    expect(session.sent("kb.analyze")).toEqual([{ kb: "K1", depth: "L3", embedded: true }]);
    expect(screen.getByTestId("analysis-cost").textContent).toContain("About 107,000 tokens. About 0.1234 USD");
    expect(screen.getByTestId("analysis-left").textContent).toContain("2 kept on this computer");
    expect(session.sent("runtime.serve")).toEqual([]);
    await press("start");
    await waitFor(() => expect(screen.getByTestId("analysis-progress").textContent).toBe("3 of 8"));
    await waitFor(() => screen.getByTestId("analysis-report"));
    expect(session.sent("runtime.serve")).toEqual([{ kb: "K1", worklist_id: "wl-1", budget_tokens: 107000 }]);
    expect(screen.getByTestId("analysis-report").textContent).toContain("8 documents read");
    expect(screen.queryByTestId("analysis-go_on")).toBe(null);
    expect(seen.reloads).toBe(1);
    await press("close");
    expect(seen.moves).toEqual([{ screen: "dashboard" }]);
    expect(talkOf(session, "K1").analysis).toBe(null);
  });

  it("stops a run on request, keeps its report and can go on", async () => {
    const states = [going(2, 8)];
    const session = daemon({ P1: [ended(PREPARED)], S1: states });
    draw(session);
    await press("prepare");
    await press("start");
    await press("stop");
    expect(screen.getByTestId("analysis").textContent).toContain("Stopping…");
    expect(session.sent("job.cancel")).toEqual([{ job_id: "S1" }]);
    states.push(ended({ ...REPORT, stopped: "cancelled", items: 2, remaining: 6 }));
    await waitFor(() => screen.getByTestId("analysis-report"));
    expect(screen.getByTestId("analysis-report").textContent).toContain("6 left");
    await press("go_on");
    await waitFor(() => expect(session.sent("kb.analyze")).toHaveLength(2));
  });

  it("lets the user try again a Stop that failed, and keeps the focus in the panel", async () => {
    const session = daemon({ S1: [going(2, 8)] });
    const call = session.call;
    let refused = false;
    session.call = (method, params) => {
      if (method !== "job.cancel" || refused) return call(method, params);
      refused = true;
      return Promise.reject(new Error("no answer"));
    };
    talkOf(session, "K1").analysis = { serve: "S1", depth: "L2" }; // found again
    draw(session, { asked: false });
    await press("stop");
    await waitFor(() => expect(screen.getByTestId("analysis-note").textContent).not.toBe(""));
    expect(document.activeElement).toBe(screen.getByTestId("analysis"));
    await press("stop");
    expect(screen.getByTestId("analysis").textContent).toContain("Stopping…");
    expect(session.sent("job.cancel")).toHaveLength(1);
  });

  it("counts the documents the model could not finish, and offers no other try", async () => {
    const session = daemon({ S1: [ended({ ...REPORT, failed: 2 })] });
    talkOf(session, "K1").analysis = { serve: "S1", depth: "L2" };
    draw(session, { asked: false });
    await waitFor(() => screen.getByTestId("analysis-report"));
    expect(screen.getByTestId("analysis-report").textContent).toContain("6 documents read2 documents could not be finished");
    expect(screen.queryByTestId("analysis-go_on")).toBe(null);
  });

  it("runs once on a double click, and keeps the run in sight", async () => {
    const session = daemon({ P1: [ended(PREPARED)], S1: [going(1, 8)] });
    draw(session);
    const twice = async (name) => {
      const button = await waitFor(() => screen.getByTestId(`analysis-${name}`));
      fireEvent.click(button);
      fireEvent.click(button);
    };
    await twice("prepare");
    await twice("start");
    await waitFor(() => screen.getByTestId("analysis-stop"));
    expect(session.sent("kb.analyze")).toHaveLength(1);
    expect(session.sent("runtime.serve")).toHaveLength(1);
  });

  it("finds its run again after another screen, and a run of another page after a reload", async () => {
    const session = daemon({ P1: [ended(PREPARED)], S1: [going(1, 8), going(2, 8)] });
    draw(session);
    await press("prepare");
    await press("start");
    await waitFor(() => screen.getByTestId("analysis-progress"));
    cleanup();
    draw(session, { asked: false });
    await waitFor(() => expect(screen.getByTestId("analysis-progress").textContent).toBe("2 of 8"));
    cleanup();
    const running = [{ job_id: "S9", kind: "runtime_serve", state: "running" }];
    draw(daemon({ S9: [going(5, 9)] }, { running }), { asked: false });
    await waitFor(() => expect(screen.getByTestId("analysis-progress").textContent).toBe("5 of 9"));
    cleanup();
    // prepared elsewhere: it may be for the placement of documents, so there is nothing to agree to
    const other = [{ job_id: "P9", kind: "analyze", state: "running" }];
    draw(daemon({ P9: [going(1, 2), ended(PREPARED)] }, { running: other }), { asked: false });
    await waitFor(() => screen.getByTestId("analysis"));
    await waitFor(() => expect(screen.queryByTestId("analysis")).toBe(null));
  });

  it("asks for a model first, says when there is nothing to read or another task runs", async () => {
    const seen = draw(daemon({}, { providers: [] }));
    await press("settings");
    expect(seen.moves).toEqual([{ screen: "settings" }]);
    cleanup();
    draw(daemon({ P1: [ended({ ...PREPARED, items: 0 })] }));
    await press("prepare");
    await waitFor(() => expect(screen.getByTestId("analysis").textContent).toContain("There is nothing to read."));
    expect(screen.queryByTestId("analysis-start")).toBe(null);
    cleanup();
    draw(daemon({}, { fail: { "kb.analyze": "job_running" } }));
    await press("prepare");
    await waitFor(() => expect(screen.getByTestId("analysis-note").textContent).toContain("Another task is running"));
    cleanup();
    draw(daemon({ P1: [ended(PREPARED)] }, { fail: { "runtime.serve": "job_running" } }));
    await press("prepare");
    await press("start");
    await waitFor(() => expect(screen.getByTestId("analysis-note").textContent).toContain("Another task is running"));
    screen.getByTestId("analysis-start"); // the estimate is still there
  });

  it("stays out of the way until it is asked for", async () => {
    draw(daemon({}), { asked: false });
    await waitFor(() => screen.getByTestId("analysis-note"));
    expect(screen.queryByTestId("analysis")).toBe(null);
  });
});
