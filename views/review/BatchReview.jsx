import { useState } from "preact/hooks";
import { translator } from "../shared/i18n.js";
import { Going, Moved, useMoved } from "../shared/Moved.jsx";
import { Path, Waiting } from "../shared/parts.jsx";
import { useView } from "../shared/useView.js";
import { SheetReview } from "./SheetReview.jsx";

// A title made from the file's name says nothing more than the name.
const bare = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");

const FIRST = 8; // rows of a group at first: in a conversation the whole page is unrolled, and the buttons are under it
const PAGE = 200;

// `data` is the result of review.get: the least sure rows first. The page groups them by what is
// proposed, so that one tick answers for a whole group. A gesture on a row only ticks it: the one
// button at the bottom saves. The app gives `open` (shows one bundle) and `moves` (Moved.jsx).
// It gives `kept` too, where the ticks wait while the user compares one bundle.
export function BatchReview({ transport, open: openOne, moves, kept = {} }) {
  const view = useView(transport);
  const { envelope, message, busy: saving, act, tell, reload } = view;
  const moved = useMoved(moves, reload);
  const busy = saving || moved.moving;
  const [ticks, setTicks] = useState(kept.ticks ?? null); // null: what the list preselects
  const [picks, setPicks] = useState(kept.picks ?? {}); // the values chosen instead of the proposals
  const [held, setHeld] = useState(null); // the list as it was at the first gesture: no row moves under the hand

  if (!envelope) return <Waiting message={message} />;
  if (envelope.data.kind === "sheet") return <SheetReview view={view} />;
  const say = translator(envelope.lang);
  const data = held ?? envelope.data;
  // the same list shows where to file a document, what a document is still worth, or which
  // proposed bundles to validate (a row is then a bundle: its id, its document to read)
  const worth = data.kind === "capitalisation";
  const bundles = data.kind === "bundles";
  const area = worth ? "capitalise" : bundles ? "bundles" : "review";
  const t = (key, values) => say(`${area}.${key}`, values);
  const label = (value) =>
    area !== "review" ? t(value) : data.options.find((o) => o.value === value)?.label || value;
  const open = data.rows.filter((row) => !row.decided);
  const waiting = open.filter((row) => !row.sure);
  const filed = open.filter((row) => row.sure); // telcontar is sure of them: to check, not to decide
  const decided = data.rows.filter((row) => row.decided);
  const changeable = (row) => !row.decided || worth; // a disposition can change until the plan is made
  const valueOf = (row) => picks[row.doc_id] ?? row.decided ?? row.proposal?.value ?? "";
  // the sure bundles come ticked: validating them is one gesture
  const ticked = ticks ?? new Set(open.filter((r) => r.proposal?.stage === "sure").map((r) => r.doc_id));
  const chosen = data.rows.filter((row) => ticked.has(row.doc_id) && changeable(row));

  const gesture = (nextTicks, nextPicks = picks) => {
    setTicks(nextTicks);
    setPicks(nextPicks);
    Object.assign(kept, { ticks: nextTicks, picks: nextPicks });
    setHeld(nextTicks.size || Object.keys(nextPicks).length ? data : null);
  };
  const toggle = (rows, on) => {
    const next = new Set(ticked);
    for (const row of rows) on && valueOf(row) ? next.add(row.doc_id) : next.delete(row.doc_id);
    gesture(next);
  };
  const pick = (rows, value) =>
    gesture(new Set([...ticked, ...rows.map((r) => r.doc_id)]), {
      ...picks,
      ...Object.fromEntries(rows.map((r) => [r.doc_id, value])),
    });
  const allTicked = (rows) => rows.some(valueOf) && rows.every((r) => !valueOf(r) || ticked.has(r.doc_id));

  const confirm = async () => {
    const decisions = chosen.map((row) => {
      const value = valueOf(row); // always sent: the server records what was on screen
      return { doc_id: row.doc_id, action: !row.decided && value === row.proposal?.value ? "accept" : "change", value, seen: row.seen ?? undefined };
    });
    // The server leaves out a decision whose proposal changed since: the row comes back as it was.
    const lost = (next) =>
      decisions.filter((d) => next.data.rows.some((r) => r.doc_id === d.doc_id && r.decided !== d.value)).length;
    const next = await act("decide", { decisions }, (after) => {
      const missed = lost(after);
      const saved = decisions.length - missed;
      return [saved && t("saved", { count: saved }), missed && say("review.not_saved", { count: missed })]
        .filter(Boolean)
        .join(" ");
    });
    if (!next) return;
    setTicks(null);
    setPicks({});
    Object.assign(kept, { ticks: null, picks: {} });
    setHeld(null);
    if (bundles) moved.start(next.then);
    const count = decisions.length - lost(next);
    if (count) tell([t("told", { count }), next.then?.job_id && say("moved.told", { plan: next.then.plan_id })].filter(Boolean).join(" "));
  };

  const choose = (rows, value, testid, name, placeholder) => (
    <select
      aria-label={name}
      data-testid={testid}
      disabled={busy}
      value={value}
      onChange={(event) => pick(rows, event.currentTarget.value)}
    >
      <option value="" disabled>
        {placeholder}
      </option>
      {data.options.map((o) => (
        <option key={o.value} value={o.value}>
          {label(o.value)}
        </option>
      ))}
    </select>
  );

  const grouped = (rows) => {
    const groups = new Map();
    for (const row of rows) {
      const key = !row.proposal ? "" : bundles ? row.proposal.stage || "unsure" : row.proposal.value;
      groups.set(key, [...(groups.get(key) || []), row]);
    }
    // a proposal takes one click: those first
    return [...groups].sort(([a], [b]) => !a - !b).map(([key, rows]) => {
      const first = picks[rows[0].doc_id];
      const common = first && rows.every((r) => picks[r.doc_id] === first) ? first : "";
      return (
        <section class="group" key={key}>
          <header>
            <label>
              <input
                type="checkbox"
                disabled={busy || !rows.some(valueOf)}
                checked={allTicked(rows)}
                onChange={(event) => toggle(rows, event.currentTarget.checked)}
              />
              <span>{heading(key)}</span>
            </label>
            <span class="muted">{say("review.count", { count: rows.length })}</span>
            {rows.length > 1 && (
              <span class="all quietly">
                {choose(rows, common, `change-group-${key || "none"}`, `${t("move_all")} ${heading(key)}`, t("move_all"))}
              </span>
            )}
          </header>
          <Rows rows={rows} draw={row} say={say} />
        </section>
      );
    });
  };
  const heading = (key) => (!key ? t("no_proposal") : bundles ? t(key) : label(key));
  const row = (row) => {
    const Text = changeable(row) ? "label" : "div"; // the text ticks the row too
    return (
      <li class="case" key={row.doc_id} data-testid={`row-${row.doc_id}`}>
        {changeable(row) ? (
          <input
            type="checkbox"
            id={`tick-${row.doc_id}`}
            aria-label={row.path}
            data-testid={`select-${row.doc_id}`}
            disabled={busy || !valueOf(row)}
            checked={ticked.has(row.doc_id)}
            onChange={(event) => toggle([row], event.currentTarget.checked)}
          />
        ) : (
          <span />
        )}
        <Text class="text" for={changeable(row) ? `tick-${row.doc_id}` : undefined}>
          <span>
            <Path path={row.path} />
          </span>
          {row.title && !bare(row.path).includes(bare(row.title)) && <span class="muted">{row.title}</span>}
          {row.note && (
            <span class="muted" dir="auto">
              {row.note}
            </span>
          )}
          {!bundles && row.proposal?.stage && (
            // how the category was found, or what protects the document from the trash
            <span class="muted">{say.code(worth ? "capitalise." : "review.from_", row.proposal.stage)}</span>
          )}
          {row.alternatives.map((other) => (
            <span key={other.label} class="muted">
              {bundles && `${say(`bundle.${other.value}`)}${say("plan.colon")}`}
              <bdi>{other.label}</bdi>
            </span>
          ))}
        </Text>
        <div class="choose quietly">
          {!row.decided && !bundles && row.proposal?.confidence != null && (
            <span class="sure number" title={t("confidence")}>
              {say.percent(row.proposal.confidence)}
            </span>
          )}
          {changeable(row)
            ? choose([row], valueOf(row), `change-${row.doc_id}`, `${t("move_to")} ${row.path}`, t("move_to"))
            : <span>{bundles ? say(`bundle.${row.decided}`) : label(row.decided)}</span>}
          {bundles && openOne && (
            <button type="button" data-testid={`open-${row.doc_id}`} aria-label={`${t("open")} ${row.title || row.path}`} onClick={() => openOne(row.doc_id)}>
              {t("open")}
            </button>
          )}
        </div>
      </li>
    );
  };

  // the other members of the bundles about to be validated, by role; an old version in the archive stays
  const others = bundles ? chosen.filter((row) => valueOf(row) === "validated").flatMap((row) => row.alternatives) : [];
  const going = (role) => others.filter((o) => o.value === role && !(role === "superseded" && /^_archive\//i.test(o.label))).length;
  const acting = open.length > 0 || chosen.length > 0;
  return (
    <>
      <h1 data-testid="title">{t("title")}</h1>
      <p class="lead" data-testid="summary">
        {waiting.length ? t("summary", { open: waiting.length }) : t(filed.length ? "all_filed" : data.rows.length ? "all_decided" : "empty")}
        {data.total > data.rows.length && ` ${t("cut", { shown: data.rows.length, total: data.total })}`}
      </p>
      {waiting.length > 0 && (
        <label class="choice">
          <input
            type="checkbox"
            data-testid="all"
            disabled={busy || !waiting.some(valueOf)}
            checked={allTicked(waiting)}
            onChange={(event) => toggle(waiting, event.currentTarget.checked)}
          />
          {t("all")}
        </label>
      )}
      {grouped(waiting)}
      {filed.length > 0 && (
        <Fold title={t("filed", { count: filed.length })} testid="filed">
          {() => grouped(filed)}
        </Fold>
      )}
      {decided.length > 0 && (
        <Fold title={t("decided", { count: decided.length })} small={decided.length <= 10}>
          {() => <Rows rows={decided} draw={row} say={say} />}
        </Fold>
      )}
      <div class="decision" hidden={!acting && !message}>
        {acting && (
          <button class="yes" data-testid="accept" disabled={busy || !chosen.length} onClick={confirm}>
            {chosen.length ? t("accept", { count: chosen.length }) : t("accept_none")}
          </button>
        )}
        {(acting || message) && !(bundles && !chosen.length) && (
          <p class="aside">{bundles ? <Going say={say} trash={going("duplicate")} archive={going("superseded")} /> : t("after")}</p>
        )}
        <p role="status" data-testid="result">
          {message}
        </p>
        <Moved say={say} moved={moved} moves={moves} />
      </div>
    </>
  );
}

function Rows({ rows, draw, say }) {
  const [shown, setShown] = useState(FIRST);
  const left = rows.length - shown;
  const cut = left > 2; // no button for one or two rows
  return (
    <>
      <ul>{(cut ? rows.slice(0, shown) : rows).map(draw)}</ul>
      {cut && (
        <button type="button" class="more" onClick={() => setShown(shown + PAGE)}>
          {say("plan.more", { count: Math.min(left, PAGE) })}
        </button>
      )}
    </>
  );
}

// Draws its rows only once it is open: there can be thousands.
function Fold({ title, small = false, testid, children }) {
  const [open, setOpen] = useState(small);
  return (
    <details class="fold" data-testid={testid} open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{title}</summary>
      {open && children()}
    </details>
  );
}
