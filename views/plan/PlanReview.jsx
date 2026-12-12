import { useEffect, useState } from "preact/hooks";
import { translator } from "../shared/i18n.js";
import { Tree } from "../shared/Tree.jsx";

// `data` is the result of plan.preview.
export function PlanReview({ transport }) {
  const [envelope, setEnvelope] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const report = (error) => setMessage(`${error.code}: ${error.message}`);

  useEffect(() => {
    transport.onData(setEnvelope);
    transport.load().then(setEnvelope, report);
  }, [transport]);

  if (!envelope) return <p data-testid="result">{message || "..."}</p>;
  const t = translator(envelope.lang);
  const plan = envelope.data;

  const approve = async () => {
    setBusy(true);
    try {
      setEnvelope(await transport.act("approve", { confirm_token: plan.confirm_token }));
      setMessage(t("plan.approved"));
    } catch (error) {
      report(error);
    }
    setBusy(false);
  };
  // What the plan changes: the documents before, and where they go. The trash is not a folder.
  const moved = plan.changes.filter((c) => c.outcome === "ok" && c.to);
  const before = moved.map((c) => c.from).filter(Boolean);
  const after = moved.map((c) => c.to).filter((to) => !to.startsWith(".tct/"));
  const waiting = plan.state === "previewed" || plan.state === "draft";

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
        {t(`plan.state_${plan.state}`)}
      </p>
      <ul data-testid="checks">
        {plan.checks.map((check, i) => (
          <li key={i} class={check.level === "error" ? "error" : "warn"}>
            {check.code}: {check.path}
          </li>
        ))}
      </ul>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>{t("plan.op")}</th>
            <th>{t("plan.from")}</th>
            <th>{t("plan.to")}</th>
          </tr>
        </thead>
        <tbody>
          {plan.changes.map((change) => (
            <tr key={change.seq}>
              <td>{change.seq + 1}</td>
              <td class={change.outcome === "failed" ? "failed" : ""}>{change.op}</td>
              <td>{change.from}</td>
              <td>{change.to}</td>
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
          <Tree id="tree-after" paths={after} />
        </section>
      </div>
      <div class="actions">
        <button data-testid="approve" disabled={busy || !waiting || !plan.ok} onClick={approve}>
          {t("common.approve")}
        </button>
      </div>
      <p role="status" data-testid="result">
        {message}
      </p>
    </>
  );
}
