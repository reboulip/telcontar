import { useEffect, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Star } from "../shared/parts.jsx";

export const POLICY = "policy-";

// What waits for the user's word in a base: the plans (draft, previewed) and the newest proposed
// policy. null while it is read.
export function usePending(session, kb) {
  const [found, setFound] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.all([
      session.call("plan.list", { kb, states: ["draft", "previewed"] }),
      session.call("kb.policy", { kb }),
    ])
      .then(([plans, policy]) => {
        const proposed = policy.versions.filter((v) => v.status === "proposed").map((v) => v.version);
        const waiting = plans.plans.filter((plan) => !plan.rejected);
        const rejected = plans.plans.filter((plan) => plan.rejected);
        if (live) setFound({ plans: waiting, rejected, proposed: proposed.length ? [Math.max(...proposed)] : [] });
      })
      .catch((error) => live && setFound({ plans: [], rejected: [], proposed: [], error: problem(error) }));
    return () => {
      live = false;
    };
  }, [session, kb]);
  return found;
}

export function PendingList({ found, navigate, t }) {
  const open = (obj) => () => navigate({ screen: "plans", obj });
  return (
    <ul class="rows" data-testid="plans">
      {found.proposed.map((version) => (
        <li key={`policy-${version}`}>
          <button type="button" class="open" onClick={open(`${POLICY}${version}`)}>
            <Star />
            <span class="what">
              <strong>{t("app.policy_line", { version })}</strong>
              <span class="muted">{t("app.policy_about")}</span>
            </span>
          </button>
        </li>
      ))}
      {found.plans.map((plan) => (
        <PlanRow key={plan.plan_id} plan={plan} waits open={open(plan.plan_id)} t={t} />
      ))}
    </ul>
  );
}

export function PlanRow({ plan, waits, open, t }) {
  return (
    <li>
      <button type="button" class="open" onClick={open}>
        {waits && <Star />}
        <span class="what">
          <strong>{t.said(plan.title)}</strong>
          <span class="muted">
            {t("app.plan_line", { ops: plan.ops })}
            {plan.created_at && `, ${t("app.proposed", { at: t.when(plan.created_at) })}`}
          </span>
        </span>
      </button>
    </li>
  );
}
