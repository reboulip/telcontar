import { useState } from "preact/hooks";
import { problem } from "./i18n.js";

// What a validated bundle moves (`bundle.apply`): the files, then the way back. `moves` is given by the
// app only: { follow(job_id), undo(plan_id) }. Elsewhere nobody can follow a job, nor undo.
export function useMoved(moves, reload) {
  const [state, setState] = useState(null); // what bundle.apply answered + step: moving | done | undone | error, and
  // `stayed`: how many files could not move (open in another program, a name already taken)
  const step = (name, more) => setState((before) => ({ ...before, ...more, step: name }));
  const settle = async (work, end) => {
    try {
      const counts = (await work())?.counts ?? {};
      step(end, { stayed: (counts.failed || 0) + (counts.skipped || 0) + (counts.kept || 0) });
    } catch (error) {
      step("error", { error: problem(error) });
    }
    reload();
  };
  const start = (then) => {
    setState(then?.plan_id || then?.kept_elsewhere || then?.lead_gone ? { ...then, step: then.job_id ? "moving" : "" } : null);
    if (then?.job_id && moves) settle(() => moves.follow(then.job_id), "done");
  };
  const undo = () => {
    step("moving");
    settle(() => moves.undo(state.plan_id), "undone");
  };
  return { state, start, undo, moving: state?.step === "moving" && Boolean(moves) };
}

export function Moved({ say, moved, moves }) {
  const { state, undo } = moved;
  if (!state) return null;
  const { step, stayed, trashed: trash, archived: archive } = state;
  const t = (key, values) => say(`moved.${key}`, values);
  const files = [trash && t("trash", { count: trash }), archive && t("archive", { count: archive })].filter(Boolean).join(" ");
  return (
    <div class="moved" role="status" data-testid="moved">
      <p>
        {step === "error" ? (
          <span class="error">{state.error}</span>
        ) : (
          state.plan_id && (stayed ? t(`${step}_but`, { count: stayed }) : step === "undone" ? t("undone") : state.approval_required ? t("waits") : `${t(step === "done" ? "done" : "moving")} ${files}`)
        )}
        {state.kept_elsewhere > 0 && step !== "undone" && ` ${t("kept_elsewhere", { count: state.kept_elsewhere })}`}
        {state.lead_gone > 0 && step !== "undone" && ` ${t("lead_gone", { count: state.lead_gone })}`}
      </p>
      {moves && step === "done" && (
        <button type="button" data-testid="undo" onClick={undo}>
          {say("journal.undo")}
        </button>
      )}
    </div>
  );
}

// Before the click: how many files go where. Nothing to say when none does.
export function Going({ say, trash, archive }) {
  const t = (key, values) => say(`moved.${key}`, values);
  if (!trash && !archive) return t("nothing");
  return [t("on_validate"), trash > 0 && t("trash", { count: trash }), archive > 0 && t("archive", { count: archive })].filter(Boolean).join(" ");
}
