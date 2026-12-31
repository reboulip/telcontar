import { useEffect, useState } from "preact/hooks";
import { followJob } from "./jobs.js";
import { talkOf } from "./talk.js";

// Where each finding is dealt with, the most useful first.
const PLACES = {
  read_by_hand: { screen: "reviews", obj: "hand" },
  duplicates: { screen: "reviews" },
  superseded_in_reference: { screen: "reviews", obj: "bundles-current" },
  open_contradictions: { screen: "reviews", obj: "bundles-current" },
  outside_plan: { screen: "dialogue", obj: "ventilate" },
  low_reliability: { screen: "dashboard", obj: "analyse" },
};
const CHECK = { screen: "dialogue", obj: "check" };
const SHOWN = 2;

export const forgetHealth = (session, kb) => (talkOf(session, kb).health = null);

// One check for each opening of the base, after the scan that runs if there is one. The user did not
// ask for it: when it fails, it says nothing.
async function check(session, kb, jobs) {
  try {
    const scan = jobs.find((job) => job.kind === "scan");
    if (scan) await followJob(session.call, scan.job_id).catch(() => {});
    return { ...(await session.call("kb.check_new", { kb })).new };
  } catch {
    return {};
  }
}

// One line of the dashboard, only when the health check found something new. `ready`: what the page
// shows first was read. `named`: the row of the naming convention already tells of the names.
export function Health({ session, kb, jobs, ready, named, navigate, t }) {
  const [found, setFound] = useState({});
  useEffect(() => {
    if (!ready) return undefined;
    let live = true;
    const talk = talkOf(session, kb);
    talk.health ||= check(session, kb, jobs); // kept: another screen and back does not check again
    talk.health.then((result) => live && setFound(result));
    return () => {
      live = false;
    };
  }, [session, kb, ready]);
  const kinds = [...new Set([...Object.keys(PLACES), ...Object.keys(found)])];
  const news = kinds.filter((kind) => found[kind] && !(named && kind === "nonconforming_names"));
  const first = news.slice(0, news.length === SHOWN + 1 ? SHOWN + 1 : SHOWN);
  const others = news.slice(first.length);
  const link = (kinds, place, text) => (
    <button
      type="button"
      class="plain"
      onClick={() => {
        for (const kind of kinds) delete found[kind]; // seen: the line does not say it again
        navigate(place);
      }}
    >
      {text}
    </button>
  );
  return (
    <div class="health" role="status" data-testid="health">
      {news.length > 0 && t("dashboard.health")}
      {first.map((kind) => link([kind], PLACES[kind] || CHECK, t(`dashboard.health_${kind}`, { count: found[kind] })))}
      {others.length > 0 && link(others, CHECK, t("dashboard.health_others", { count: others.length }))}
    </div>
  );
}
