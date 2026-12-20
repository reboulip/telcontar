import { useEffect, useState } from "preact/hooks";

const PAGE = 50;

// Screen 6: the history of the base, the plans the user can take back, the trash they can restore.
// No purge here: emptying the trash stays in the terminal, with its confirmation.
export function Journal({ session, kb, t }) {
  const [found, setFound] = useState(null);
  const [events, setEvents] = useState({ items: [], next: null });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const said = (error) => setNote(`${error.code}: ${error.message}`);

  const more = (cursor) =>
    session.call("kb.log", { kb, limit: PAGE, ...(cursor ? { cursor } : {}) }).then(
      (page) =>
        setEvents((before) => ({
          items: cursor ? [...before.items, ...page.events] : page.events,
          next: page.next_cursor,
        })),
      said,
    );

  const load = () =>
    Promise.all([
      session.call("plan.list", { kb, states: ["applied", "partially_applied"] }),
      session.call("trash.list", { kb }),
    ]).then(([plans, trash]) => setFound({ plans: plans.plans, batches: trash.batches }), said);

  useEffect(() => {
    load();
    more(null);
  }, [session, kb]);

  const act = async (work, done) => {
    setBusy(true);
    setNote("");
    try {
      setNote(done(await work()));
      await load();
      await more(null);
    } catch (error) {
      said(error);
    }
    setBusy(false);
  };

  if (!found) return <p>{note || t("app.loading")}</p>;
  return (
    <>
      <h2>{t("journal.applied")}</h2>
      {!found.plans.length && <p data-testid="no-applied">{t("journal.no_plan")}</p>}
      <ul class="app-list" data-testid="applied">
        {found.plans.map((plan) => (
          <li key={plan.plan_id}>
            <bdi>{t("journal.plan_line", { title: plan.title, state: plan.state, ops: plan.ops })}</bdi>{" "}
            <button
              type="button"
              disabled={busy}
              data-testid={`undo-${plan.plan_id}`}
              onClick={() =>
                act(
                  () => session.call("plan.undo", { kb, plan_id: plan.plan_id }),
                  () => t("journal.undone", { title: plan.title }),
                )
              }
            >
              {t("journal.undo")}
            </button>
          </li>
        ))}
      </ul>
      <h2>{t("journal.trash")}</h2>
      {!found.batches.length && <p data-testid="empty-trash">{t("journal.empty_trash")}</p>}
      <ul class="app-list" data-testid="trash">
        {found.batches.map((batch) => (
          <li key={batch.batch}>
            <bdi>
              {t("journal.batch_line", { at: batch.at || "?", count: batch.entries, reason: batch.reason || "-" })}
            </bdi>{" "}
            <button
              type="button"
              disabled={busy}
              data-testid={`restore-${batch.batch}`}
              onClick={() =>
                act(
                  () => session.call("trash.restore", { kb, batch: batch.batch }),
                  (restored) => t("journal.restored", { count: restored.restored.length }),
                )
              }
            >
              {t("journal.restore")}
            </button>
          </li>
        ))}
      </ul>
      <p role="status" data-testid="result">
        {note}
      </p>
      <h2>{t("journal.history")}</h2>
      <ul class="app-list" data-testid="history">
        {events.items.map((event) => (
          <li key={event.id}>
            <span class="muted">{event.at}</span> <bdi>{event.summary}</bdi>
          </li>
        ))}
      </ul>
      {events.next && (
        <button
          type="button"
          data-testid="more"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            await more(events.next); // never rejects: `said` shows the failure
            setBusy(false);
          }}
        >
          {t("journal.more")}
        </button>
      )}
    </>
  );
}
