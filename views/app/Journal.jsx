import { useEffect, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Waiting } from "../shared/parts.jsx";

const PAGE = 50;

// An event of the history in words; the engine's own (English) line for a kind this page does not know.
function lineOf({ kind, data = {}, summary }, t) {
  const values = { ...data, ...data.counts, count: data.units?.length ?? data.counts?.done ?? 0 };
  const said = kind && t.code("journal.kind_", kind.replace(".", "_"), values);
  return said && said !== kind.replace(".", "_") ? said : summary;
}

// One group per day, newest first; the same thing done many times in a row is one line.
function daysOf(events, titles, t) {
  const days = [];
  for (const event of events) {
    const day = t.day(event.at);
    if (days.at(-1)?.day !== day) days.push({ day, lines: [] });
    const { lines } = days.at(-1);
    const text = lineOf(event, t);
    const plan = event.kind?.startsWith("plan.") && titles[event.data?.plan_id];
    if (lines.at(-1)?.text === text && lines.at(-1).plan === plan) lines.at(-1).times += 1;
    else lines.push({ id: event.id, time: t.time(event.at), text, plan, times: 1 });
  }
  return days;
}

// Screen 6: the history of the base, the plans the user can take back, the trash they can restore.
// No purge here: emptying the trash stays in the terminal, with its confirmation.
export function Journal({ session, kb, t }) {
  const [found, setFound] = useState(null);
  const [events, setEvents] = useState({ items: [], next: null });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const said = (error) => setNote(problem(error));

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
      session.call("plan.list", { kb, limit: 200 }),
      session.call("trash.list", { kb }),
    ]).then(([{ plans }, trash]) => {
      const undone = plans.filter((plan) => plan.state === "undone").map((plan) => plan.plan_id);
      const batches = trash.batches.toReversed(); // the last one first, as the plans
      const applied = plans.filter((plan) => ["applied", "partially_applied"].includes(plan.state));
      const titles = Object.fromEntries(plans.map((plan) => [plan.plan_id, t.said(plan.title)]));
      setFound({ plans: applied, undone, batches, titles });
    }, said);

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

  if (!found) return <Waiting message={note} />;
  // The files of an undone plan went back already: its batch is there only for what could not.
  const undone = found.batches.filter((b) => b.reason === "undo" || found.undone.includes(b.plan_id));
  const kept = found.batches.filter((b) => !undone.includes(b));
  const batchRow = (batch) => {
    const plan = found.plans.find((p) => p.plan_id === batch.plan_id);
    return (
      <li key={batch.batch}>
        <div class="what">
          {t("journal.batch_line", { count: batch.entries })}
          <span class="muted">
            {[batch.at && t.when(batch.at), plan ? t.said(plan.title) : batch.reason && t.code("journal.reason_", batch.reason)]
              .filter(Boolean)
              .join(", ")}
          </span>
        </div>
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
    );
  };
  return (
    <>
      <h1>{t("journal.title")}</h1>
      <p class="lead">{t("journal.about")}</p>
      <h2>{t("journal.applied")}</h2>
      {!found.plans.length && (
        <p class="muted" data-testid="no-applied">
          {t("journal.no_plan")}
        </p>
      )}
      <ul class="rows" data-testid="applied" hidden={!found.plans.length}>
        {found.plans.map((plan) => (
          <li key={plan.plan_id}>
            <div class="what">
              <bdi>{t.said(plan.title)}</bdi>
              <span class="muted">
                {t("journal.plan_line", { state: t(`plan.state_${plan.state}`), ops: plan.ops })}
                {plan.updated_at && `, ${t.when(plan.updated_at)}`}
              </span>
            </div>
            <button
              type="button"
              disabled={busy}
              data-testid={`undo-${plan.plan_id}`}
              aria-label={`${t("journal.undo")}: ${t.said(plan.title)}`}
              onClick={() =>
                act(
                  () => session.call("plan.undo", { kb, plan_id: plan.plan_id }),
                  () => t("journal.undone", { title: t.said(plan.title) }),
                )
              }
            >
              {t("journal.undo")}
            </button>
          </li>
        ))}
      </ul>
      <h2>{t("journal.trash")}</h2>
      {!kept.length && (
        <p class="muted" data-testid="empty-trash">
          {t("journal.empty_trash")}
        </p>
      )}
      <ul class="rows" data-testid="trash" hidden={!kept.length}>
        {kept.map(batchRow)}
      </ul>
      {undone.length > 0 && (
        <details class="fold" data-testid="undone-batches">
          <summary>{t("journal.undone_batches", { count: undone.length })}</summary>
          <p class="muted">{t("journal.undone_about")}</p>
          <ul class="rows">{undone.map(batchRow)}</ul>
        </details>
      )}
      <h2>{t("journal.history")}</h2>
      <div class="history" data-testid="history">
        {daysOf(events.items, found.titles, t).map(({ day, lines }) => (
          <section key={day}>
            <h3>{day}</h3>
            <ul>
              {lines.map((line) => (
                <li key={line.id}>
                  <span class="muted number">{line.time}</span>
                  <span>
                    <bdi>{line.text}</bdi>
                    {line.plan && <bdi class="muted"> {line.plan}</bdi>}
                    {line.times > 1 && <span class="muted"> ({t("journal.times", { count: line.times })})</span>}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      {events.next && (
        <div class="actions">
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
        </div>
      )}
      <p role="status" class="toast" data-testid="result">
        {note}
      </p>
    </>
  );
}
