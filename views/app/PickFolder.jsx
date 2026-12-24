import { useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { runJob } from "./jobs.js";

// The folder dialog of the system, next to the field of a path. Windows only: the browser and the
// daemon are on the same computer. Elsewhere, and when it fails, the user types the path.
export function PickFolder({ session, onPick, t }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  if (!/^Win/.test(globalThis.navigator?.platform || "")) return null;
  const pick = async () => {
    setOpen(true);
    setNote(t("bases.picking"));
    try {
      const { path } = await runJob(session.call, "kb.pick_folder", {});
      if (path) onPick(path);
      setNote("");
    } catch (error) {
      setNote(problem(error));
    }
    setOpen(false);
  };
  return (
    <div class="actions pick">
      <button type="button" data-testid="pick-folder" disabled={open} onClick={pick}>
        {t("bases.pick")}
      </button>
      <span role="status" class="muted">
        {note}
      </span>
    </div>
  );
}
