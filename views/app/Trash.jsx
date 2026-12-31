import { useEffect, useRef, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";

export function useOldTrash(session, kb) {
  const [old, setOld] = useState(null);
  useEffect(() => {
    let live = true;
    session.call("trash.old", { kb }).then((found) => live && setOld(found), () => live && setOld({ files: 0 }));
    return () => {
      live = false;
    };
  }, [session, kb]);
  return old;
}

// One row of the dashboard, only when files have been in the trash for longer than the base's limit:
// empty them, after a question that says how many. Nothing brings them back.
export function Trash({ session, kb, old, t }) {
  const [state, setState] = useState({}); // asking | busy | done: how many went | error
  const keep = useRef(null);
  useEffect(() => {
    if (state.asking) keep.current?.focus(); // the button clicked is gone
  }, [state.asking]);
  const empty = async () => {
    setState({ asking: true, busy: true });
    try {
      setState({ done: (await session.call("trash.empty_old", { kb, batches: old.batches })).files });
    } catch (error) {
      setState({ error: problem(error) });
    }
  };
  const { asking, busy, done, error } = state;
  const count = old.files;
  return (
    <ul class="rows" data-testid="trash-old">
      <li>
        <div class="what" role="status">
          {done !== undefined
            ? t("dashboard.trash_done", { count: done })
            : asking
              ? t("dashboard.trash_sure", { count })
              : t("dashboard.trash_old", { count, days: old.days })}
          {error && <span class="warn"> {error}</span>}
        </div>
        {done === undefined && !asking && (
          <button type="button" data-testid="trash-empty" onClick={() => setState({ asking: true })}>
            {t("dashboard.trash_empty")}
          </button>
        )}
        {asking && (
          <>
            <button type="button" class="no" data-testid="trash-confirm" disabled={busy} onClick={empty}>
              {t("dashboard.trash_confirm", { count })}
            </button>
            <button type="button" ref={keep} disabled={busy} onClick={() => setState({})}>
              {t("dashboard.trash_keep")}
            </button>
          </>
        )}
      </li>
    </ul>
  );
}
