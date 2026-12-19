import { useEffect, useState } from "preact/hooks";
import { PlanReview } from "../plan/PlanReview.jsx";
import { Opened } from "./Opened.jsx";

const POLICY = "policy-";

// Screen 3: the plans that wait (draft, previewed) and the newest policy proposal.
export function Plans(props) {
  const { session, kb, route, navigate, t } = props;
  if (!route.obj) return <PlanList {...props} />;
  const policy = route.obj.startsWith(POLICY);
  const transport = policy
    ? session.view("policy", route.obj.slice(POLICY.length), kb)
    : session.view("plan", route.obj, kb);
  return (
    <Opened t={t} navigate={navigate}>
      <PlanReview key={route.obj} transport={transport} />
    </Opened>
  );
}

function PlanList({ session, kb, navigate, t }) {
  const [found, setFound] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.all([
      session.call("plan.list", { kb, states: ["draft", "previewed"] }),
      session.call("kb.policy", { kb }),
    ]).then(
      ([plans, policy]) => {
        const proposed = policy.versions.filter((v) => v.status === "proposed").map((v) => v.version);
        if (live) setFound({ plans: plans.plans, proposed: proposed.length ? [Math.max(...proposed)] : [] });
      },
      (error) => live && setFound({ error }),
    );
    return () => {
      live = false;
    };
  }, [session, kb]);

  if (!found) return <p>{t("app.loading")}</p>;
  if (found.error) return <p role="alert">{`${found.error.code}: ${found.error.message}`}</p>;
  if (!found.plans.length && !found.proposed.length) return <p data-testid="empty">{t("app.no_plan")}</p>;
  return (
    <ul class="app-list" data-testid="plans">
      {found.proposed.map((version) => (
        <li key={`policy-${version}`}>
          <button type="button" onClick={() => navigate({ obj: `${POLICY}${version}` })}>
            {t("app.policy_line", { version })}
          </button>
        </li>
      ))}
      {found.plans.map((plan) => (
        <li key={plan.plan_id}>
          <button type="button" onClick={() => navigate({ obj: plan.plan_id })}>
            {t("app.plan_line", { title: plan.title, state: plan.state, ops: plan.ops })}
          </button>
        </li>
      ))}
    </ul>
  );
}
