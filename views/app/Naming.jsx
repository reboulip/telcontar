import { useEffect, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { followJob } from "./jobs.js";

// The documents that the approved naming convention would rename. null while it is read.
export function useNaming(session, kb) {
  const [found, setFound] = useState(null);
  useEffect(() => {
    let live = true;
    session.call("naming.survey", { kb }).then(
      (survey) => live && setFound(survey),
      () => live && setFound({ to_rename: 0, left_aside: {} }),
    );
    return () => {
      live = false;
    };
  }, [session, kb]);
  return found;
}

// One row of the dashboard: apply the convention to the whole base, then what was done and its undo.
export function Naming({ session, kb, found, navigate, t }) {
  const [state, setState] = useState({}); // running | done + plan, count, aside | error
  const run = async (method, params, end) => {
    setState({ ...state, running: true, progress: null, error: null });
    try {
      const started = await session.call(method, { kb, ...params });
      if (started.approval_required) return navigate({ screen: "plans", obj: started.plan_id });
      const result = started.job_id
        ? await followJob(session.call, started.job_id, {
            onProgress: (progress) => setState((before) => ({ ...before, progress })),
          })
        : null;
      setState(end(started, result));
    } catch (error) {
      setState({ ...state, running: false, error: problem(error) });
    }
  };
  const apply = () =>
    run("naming.apply", {}, (started, result) => ({
      done: true,
      plan: started.plan_id,
      count: result?.counts?.done ?? started.renames,
      aside: Object.entries(started.left_aside),
    }));
  const undo = () => run("plan.undo", { plan_id: state.plan }, () => ({}));
  const { running, progress, error, done, plan, count, aside } = state;
  let text = done ? t("dashboard.renamed", { count }) : t("dashboard.to_rename", { count: found.to_rename });
  if (running && progress?.total) text = t("dashboard.renaming", { done: progress.done, total: progress.total });
  return (
    <ul class="rows" data-testid="naming">
      <li>
        <div class="what" role="status">
          {text}
          {error && <span class="warn"> {error}</span>}
          {done && !running && aside.length > 0 && (
            <span class="muted">
              {t("policy.aside")}: {aside.map(([why, n]) => t(`policy.${why}`, { count: n })).join(", ")}
            </span>
          )}
        </div>
        {(!done || plan) && (
          <button type="button" disabled={running} onClick={done ? undo : apply}>
            {t(done ? "journal.undo" : "dashboard.apply_naming")}
          </button>
        )}
      </li>
    </ul>
  );
}
