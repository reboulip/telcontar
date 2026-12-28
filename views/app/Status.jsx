import { useState } from "preact/hooks";
import { Dashboard } from "../dashboard/Dashboard.jsx";
import { Analysis } from "./Analysis.jsx";
import { Health, forgetHealth } from "./Health.jsx";
import { runJob } from "./jobs.js";
import { JourneyRows } from "./journeys.jsx";
import { Naming, useNaming } from "./Naming.jsx";
import { PendingList, usePending } from "./Pending.jsx";

export const ANALYSE = "analyse"; // #/<kb>/dashboard/analyse opens the analysis

// Screen 2: the dashboard of the base: what waits for the user first, then its state, with a scan
// and an analysis the user starts.
export function Status({ session, kb, lang, route, navigate, t }) {
  const found = usePending(session, kb);
  const naming = useNaming(session, kb); // both sections come together: the page moves once
  const [scans, setScans] = useState(0); // a scan of this page ended: the health check starts again
  const some = found && naming && (found.plans.length > 0 || found.proposed.length > 0);
  const analyse = () => navigate({ screen: "dashboard", obj: ANALYSE });
  return (
    <Dashboard
      key={kb}
      transport={session.view("dashboard", "current", kb)}
      pages={{ "tct duplicates": () => navigate({ screen: "reviews" }), "tct analyze": analyse }}
      scan={async () => {
        await runJob(session.call, "kb.scan", { kb });
        forgetHealth(session, kb);
        setScans((count) => count + 1);
      }}
      analyse={analyse}
      journeys={
        <section>
          <h2>{t("dialogue.start")}</h2>
          <JourneyRows t={t} onPick={(id) => navigate({ screen: "dialogue", obj: id })} />
        </section>
      }
    >
      {(reload, status) => (
        <>
          <Health key={scans} ready={Boolean(found && naming)} jobs={status.jobs} named={naming?.to_rename > 0} {...{ session, kb, navigate, t }} />
          <Analysis session={session} kb={kb} lang={lang} asked={route?.obj === ANALYSE} navigate={navigate} reload={reload} t={t} />
          {found && naming?.to_rename > 0 && <Naming session={session} kb={kb} found={naming} navigate={navigate} t={t} />}
          {some && (
            <section>
              <h2>{t("app.plans_title")}</h2>
              <PendingList found={found} navigate={navigate} t={t} />
            </section>
          )}
        </>
      )}
    </Dashboard>
  );
}
