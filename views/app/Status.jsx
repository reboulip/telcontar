import { Dashboard } from "../dashboard/Dashboard.jsx";
import { runJob } from "./jobs.js";

// Screen 2: the dashboard of the base, with a scan the user starts.
export function Status({ session, kb }) {
  return (
    <Dashboard
      key={kb}
      transport={session.view("dashboard", "current", kb)}
      scan={() => runJob(session.call, "kb.scan", { kb })}
    />
  );
}
