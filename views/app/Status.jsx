import { Dashboard } from "../dashboard/Dashboard.jsx";
import { runJob } from "./jobs.js";
import { PendingList, usePending } from "./Pending.jsx";

// Screen 2: the dashboard of the base: what waits for the user first, then its state, with a scan
// the user starts.
export function Status({ session, kb, navigate, t }) {
  const found = usePending(session, kb);
  const some = found && (found.plans.length > 0 || found.proposed.length > 0);
  return (
    <Dashboard
      key={kb}
      transport={session.view("dashboard", "current", kb)}
      pages={{ "tct duplicates": () => navigate({ screen: "reviews" }) }}
      scan={() => runJob(session.call, "kb.scan", { kb })}
    >
      {some && (
        <section>
          <h2>{t("app.plans_title")}</h2>
          <PendingList found={found} navigate={navigate} t={t} />
        </section>
      )}
    </Dashboard>
  );
}
