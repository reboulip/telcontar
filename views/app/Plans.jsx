import { PlanReview } from "../plan/PlanReview.jsx";
import { Waiting } from "../shared/parts.jsx";
import { Opened } from "./Opened.jsx";
import { PendingList, PlanRow, POLICY, usePending } from "./Pending.jsx";

// Screen 3: the plans that wait (draft, previewed) and the newest policy proposal.
export function Plans(props) {
  const { session, kb, route, navigate, t } = props;
  if (!route.obj) return <PlanList {...props} />;
  const policy = route.obj.startsWith(POLICY);
  const transport = policy
    ? session.view("policy", route.obj.slice(POLICY.length), kb)
    : session.view("plan", route.obj, kb);
  return (
    <Opened t={t} navigate={navigate} to={t("app.plans")}>
      <PlanReview
        key={route.obj}
        transport={transport}
        undo={policy ? undefined : () => session.call("plan.undo", { kb, plan_id: route.obj })}
      />
    </Opened>
  );
}

function PlanList({ session, kb, navigate, t }) {
  const found = usePending(session, kb);
  if (!found || found.error) return <Waiting message={found?.error} />;
  const nothing = !found.plans.length && !found.proposed.length;
  return (
    <>
      <h1>{t("app.plans_title")}</h1>
      <p class="lead" data-testid={nothing ? "empty" : undefined}>
        {t(nothing ? "app.no_plan" : "app.plans_about")}
      </p>
      {nothing && (
        <button type="button" class="main" data-testid="start" onClick={() => navigate({ screen: "dialogue", obj: "ventilate" })}>
          {t("dialogue.journey_ventilate")}
        </button>
      )}
      {!nothing && <PendingList found={found} navigate={navigate} t={t} />}
      {found.rejected.length > 0 && (
        <details class="fold" data-testid="rejected">
          <summary>{t("app.rejected", { count: found.rejected.length })}</summary>
          <ul class="rows">
            {found.rejected.map((plan) => (
              <PlanRow key={plan.plan_id} plan={plan} open={() => navigate({ obj: plan.plan_id })} t={t} />
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
