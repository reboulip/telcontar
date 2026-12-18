import { useRef, useState } from "preact/hooks";
import { loading, translator } from "../shared/i18n.js";
import { Tree } from "../shared/Tree.jsx";
import { Picker } from "../shared/Picker.jsx";
import { useView } from "../shared/useView.js";
import { PolicyReview } from "./PolicyReview.jsx";

const parent = (path) => path.split("/").slice(0, -1).join("/");
const WAITING = ["draft", "previewed"];
const EDITABLE = [...WAITING, "approved"];
const OPEN_UP_TO = 50; // a larger plan shows its intents first, its operations folded

// The page of a plan (`data` is the result of plan.preview) and of a policy (`kb.policy`).
export function PlanReview({ transport }) {
  const view = useView(transport);
  const { envelope, message, busy, act, tell } = view;
  const [note, setNote] = useState("");
  const seen = useRef(new Set()); // a folder a change emptied stays a choice

  if (!envelope) return <p data-testid="result">{message || loading()}</p>;
  const t = translator(envelope.lang);
  if (envelope.view === "policy") return <PolicyReview view={view} t={t} />;
  const plan = envelope.data;

  // What the plan changes: the documents before, and where they go. The trash is not a folder.
  const moved = plan.changes.filter((c) => c.outcome === "ok" && c.to);
  const before = moved.map((c) => c.from).filter(Boolean);
  const after = moved.map((c) => c.to).filter((to) => !to.startsWith(".tct/"));
  const editable = EDITABLE.includes(plan.state) && !plan.truncated;
  const made = plan.changes.filter((c) => c.op === "mkdir" && c.to).map((c) => c.to);
  for (const folder of [...(plan.folders || []), ...made, ...after.map(parent)])
    if (folder) seen.current.add(folder);
  const folders = [...seen.current].sort();

  const amend = (changes) =>
    act("amend", { revision: plan.revision, remove: [], retarget: [], ...changes });
  const retarget = (seq, folder) => {
    if (seq === "") return; // something else than a line of the plan was dropped
    const change = plan.changes.find((c) => c.seq === Number(seq));
    if (folder && change?.op === "move" && change.to && folder !== parent(change.to))
      amend({ retarget: [{ seq: change.seq, dest_dir: folder }] });
  };

  return (
    <>
      <h1 data-testid="title">{plan.title || plan.plan_id}</h1>
      {plan.rationale && <p>{plan.rationale}</p>}
      <p data-testid="summary">
        {t("plan.summary", {
          ops: plan.changes.length,
          errors: plan.counts.errors,
          warnings: plan.counts.warnings,
        })}
      </p>
      <p class="muted" data-testid="state">
        {t(plan.rejected ? "plan.state_rejected" : `plan.state_${plan.state}`)}
      </p>
      {plan.intents?.length > 0 && (
        <section data-testid="intents">
          <h2>{t("plan.intents")}</h2>
          <ul>
            {plan.intents.map((intent) => (
              <li key={intent.category} data-testid={`intent-${intent.category}`}>
                <strong>{t("plan.intent", intent)}</strong>
                {intent.definition && ` ${intent.definition}`}
                {intent.why && ` — ${t("plan.because", intent)}`}
                {intent.unless.map((u, i) => (
                  <div key={i} class="muted">
                    {t("plan.unless", { when: u.when, to: u.to || t("plan.undecided") })}
                  </div>
                ))}
              </li>
            ))}
          </ul>
        </section>
      )}
      <ul data-testid="checks">
        {plan.checks.map((check, i) => (
          <li key={i} class={check.level === "error" ? "error" : "warn"}>
            {check.code}: {check.path || check.detail}
          </li>
        ))}
      </ul>
      <details open={plan.changes.length <= OPEN_UP_TO} data-testid="operations">
        <summary>{t("plan.operations", { ops: plan.changes.length })}</summary>
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>{t("plan.op")}</th>
              <th>{t("plan.from")}</th>
              <th>{t("plan.to")}</th>
              {editable && <th>{t("plan.change")}</th>}
            </tr>
          </thead>
          <tbody>
            {plan.changes.map((change) => (
              <tr
                key={change.seq}
                data-testid={`op-${change.seq}`}
                draggable={editable && change.op === "move"}
                onDragStart={(event) => event.dataTransfer.setData("text/plain", change.seq)}
              >
                <td>{change.seq + 1}</td>
                <td class={change.outcome === "failed" ? "failed" : ""}>
                  {change.op}
                  {change.conformance && <div class="muted">{change.conformance}</div>}
                </td>
                <td>{change.from}</td>
                <td>{change.to}</td>
                {editable && (
                  <td>
                    {change.op === "move" && change.to && (
                      <Picker
                        label={`${t("plan.move_to")} ${change.seq + 1}`}
                        testid={`move-${change.seq}`}
                        placeholder={t("plan.move_to")}
                        action={t("plan.move")}
                        disabled={busy}
                        options={folders
                          .filter((folder) => folder !== parent(change.to))
                          .map((folder) => ({ value: folder, label: folder }))}
                        onPick={(folder) => retarget(change.seq, folder)}
                      />
                    )}
                    <button
                      data-testid={`remove-${change.seq}`}
                      aria-label={`${t("plan.remove")} ${change.seq + 1}`}
                      disabled={busy}
                      onClick={() => amend({ remove: [change.seq] })}
                    >
                      {t("plan.remove")}
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {plan.truncated && <p class="warn">{t("plan.truncated")}</p>}
        <div class="trees">
          <section>
            <h2>{t("plan.before")}</h2>
            <Tree id="tree-before" paths={before} />
          </section>
          <section>
            <h2>{t("plan.after")}</h2>
            <Tree id="tree-after" paths={after} onMove={editable ? retarget : undefined} />
          </section>
        </div>
      </details>
      <div class="actions">
        <button
          data-testid="approve"
          disabled={busy || !WAITING.includes(plan.state) || !plan.ok}
          onClick={async () => {
            const done = await act("approve", { confirm_token: plan.confirm_token }, t("plan.approved"));
            // `heard`: the model waits with plan_wait and gets the answer there.
            if (done && !done.heard) tell(t("plan.told_approved", { id: plan.plan_id }));
          }}
        >
          {t("plan.approve_apply")}
        </button>
        <input
          aria-label={t("plan.note")}
          placeholder={t("plan.note")}
          maxLength={500}
          value={note}
          onInput={(event) => setNote(event.currentTarget.value)}
        />
        <button
          data-testid="reject"
          disabled={busy || !EDITABLE.includes(plan.state) || plan.rejected}
          onClick={async () => {
            const done = await act("reject", { revision: plan.revision, note }, t("plan.rejected"));
            if (done && !done.heard) tell(t("plan.told_rejected", { id: plan.plan_id, note: note || "-" }));
          }}
        >
          {t("plan.reject")}
        </button>
      </div>
      <p role="status" data-testid="result">
        {message}
      </p>
    </>
  );
}
