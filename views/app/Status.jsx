import { useState } from "preact/hooks";
import { Dashboard } from "../dashboard/Dashboard.jsx";
import { Analysis } from "./Analysis.jsx";
import { Health, forgetHealth } from "./Health.jsx";
import { runJob } from "./jobs.js";
import { JourneyRows } from "./journeys.jsx";
import { Naming, useNaming } from "./Naming.jsx";
import { Trash, useOldTrash } from "./Trash.jsx";
import { PendingList, usePending } from "./Pending.jsx";

export const ANALYSE = "analyse"; // #/<kb>/dashboard/analyse opens the analysis

// Screen 2: the dashboard of the base: what waits for the user first, then its state, with a scan
// and an analysis the user starts.
export function Status({ session, kb, lang, route, navigate, t }) {
  const found = usePending(session, kb);
  const naming = useNaming(session, kb);
  const old = useOldTrash(session, kb); // the sections come together: the page moves once
  const [scans, setScans] = useState(0); // a scan of this page ended: the health check starts again
  const here = found && naming && old;
  const some = here && (found.plans.length > 0 || found.proposed.length > 0);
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
          <button type="button" class="plain" data-testid="explore" onClick={() => navigate({ screen: "explore" })}>
            {t("dashboard.explore")}
          </button>
        </section>
      }
    >
      {(reload, status) => (
        <>
          <Health key={scans} ready={Boolean(found && naming)} jobs={status.jobs} named={naming?.to_rename > 0} {...{ session, kb, navigate, t }} />
          <Analysis session={session} kb={kb} lang={lang} asked={route?.obj === ANALYSE} navigate={navigate} reload={reload} t={t} />
          {here && naming.to_rename > 0 && <Naming session={session} kb={kb} found={naming} navigate={navigate} t={t} />}
          {here && old.files > 0 && <Trash session={session} kb={kb} old={old} t={t} />}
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
