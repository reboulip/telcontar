import { useState } from "preact/hooks";
import { translator } from "../shared/i18n.js";
import { Path, Waiting } from "../shared/parts.jsx";
import { Picker } from "../shared/Picker.jsx";
import { useView } from "../shared/useView.js";

// A title made from the file's name says nothing more than the name.
const bare = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");

const FIRST = 8; // rows of a group at first: in a conversation the whole page is unrolled, and the buttons are under it
const PAGE = 200;

// `data` is the result of review.get: the least sure rows first. The page groups them by what is
// proposed, so that one tick answers for a whole group.
export function BatchReview({ transport }) {
  const { envelope, message, busy, act } = useView(transport);
  const [picked, setSelected] = useState(null); // null: what the list preselects

  if (!envelope) return <Waiting message={message} />;
  const say = translator(envelope.lang);
  const data = envelope.data;
  // the same list shows where to file a document, what a document is still worth, or which
  // proposed bundles to validate (a row is then a bundle: its id, its document to read)
  const worth = data.kind === "capitalisation";
  const area = { capitalisation: "capitalise", bundles: "bundles" }[data.kind] || "review";
  const t = (key, values) => say(`${area}.${key}`, values);
  const label = (value) =>
    area !== "review" ? t(value) : data.options.find((o) => o.value === value)?.label || value;
  const options = data.options.map((o) => ({ value: o.value, label: label(o.value) }));
  const open = data.rows.filter((row) => !row.decided);
  const waiting = open.filter((row) => !row.sure);
  const filed = open.filter((row) => row.sure); // telcontar is sure of them: to check, not to decide
  const decided = data.rows.filter((row) => row.decided);
  // the sure bundles come checked: validating them is one gesture
  const selected =
    picked ?? new Set(open.filter((r) => r.proposal?.stage === "sure").map((r) => r.doc_id));
  const chosen = open.filter((row) => selected.has(row.doc_id));
  const accepted = chosen.filter((row) => row.proposal);

  const decide = async (decisions) => {
    if (await act("decide", { decisions }, t("saved", { count: decisions.length }))) setSelected(null);
  };
  const changeTo = (rows, value) =>
    decide(rows.map((row) => ({ doc_id: row.doc_id, action: "change", value })));
  const toggle = (rows, on) => {
    const next = new Set(selected);
    for (const { doc_id } of rows) on ? next.add(doc_id) : next.delete(doc_id);
    setSelected(next);
  };
  const choose = (rows, testid, label) => (
    <Picker
      label={label}
      testid={testid}
      placeholder={t("move_to")}
      action={t("file")}
      disabled={busy || !rows.length}
      options={options}
      onPick={(value) => changeTo(rows, value)}
    />
  );

  const grouped = (rows) => {
    const groups = new Map();
    for (const row of rows) {
      const key = !row.proposal ? "" : data.kind === "bundles" ? row.proposal.stage || "unsure" : row.proposal.value;
      groups.set(key, [...(groups.get(key) || []), row]);
    }
    // a proposal takes one click: those first
    return [...groups].sort(([a], [b]) => !a - !b).map(([key, rows]) => (
      <section class="group" key={key}>
        <header>
          <label>
            <input
              type="checkbox"
              checked={rows.every((r) => selected.has(r.doc_id))}
              onChange={(event) => toggle(rows, event.currentTarget.checked)}
            />
            <span>{heading(key)}</span>
          </label>
          <span class="muted">{say("review.count", { count: rows.length })}</span>
        </header>
        <Rows rows={rows} draw={row} say={say} />
      </section>
    ));
  };
  const heading = (key) => (!key ? t("no_proposal") : data.kind === "bundles" ? t(key) : label(key));
  const row = (row) => (
    <li class="case" key={row.doc_id} data-testid={`row-${row.doc_id}`}>
      {row.decided ? (
        <span />
      ) : (
        <input
          type="checkbox"
          aria-label={row.path}
          data-testid={`select-${row.doc_id}`}
          checked={selected.has(row.doc_id)}
          onChange={(event) => toggle([row], event.currentTarget.checked)}
        />
      )}
      <div>
        <Path path={row.path} />
        {row.title && !bare(row.path).includes(bare(row.title)) && <div class="muted">{row.title}</div>}
        {row.note && (
          <div class="muted" dir="auto">
            {row.note}
          </div>
        )}
        {area !== "bundles" && row.proposal?.stage && (
          // how the category was found, or what protects the document from the trash
          <div class="muted">{say.code(worth ? "capitalise." : "review.from_", row.proposal.stage)}</div>
        )}
        {row.alternatives.map((other) => (
          <div key={other.label} class="muted">
            {data.kind === "bundles" && `${say(`bundle.${other.value}`)}${say("plan.colon")}`}
            <bdi>{other.label}</bdi>
          </div>
        ))}
      </div>
      <div class="choose quietly">
        {!row.decided && data.kind !== "bundles" && row.proposal?.confidence != null && (
          <span class="sure number" title={t("confidence")}>
            {say.percent(row.proposal.confidence)}
          </span>
        )}
        {row.decided && <span>{data.kind === "bundles" ? say(`bundle.${row.decided}`) : label(row.decided)}</span>}
        {(!row.decided || worth) &&
          // a disposition can be changed until the plan is made
          choose([row], `change-${row.doc_id}`, `${t("move_to")} ${row.path}`)}
      </div>
    </li>
  );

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
            checked={waiting.every((r) => selected.has(r.doc_id))}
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
      <div class="decision" hidden={!open.length && !message}>
        {open.length > 0 && (
          <>
            <button
              class="yes"
              data-testid="accept"
              disabled={busy || !accepted.length}
              onClick={() =>
                decide(
                  accepted.map((r) => ({
                    doc_id: r.doc_id,
                    action: "accept",
                    // what was on screen: the server drops it when the proposal changed since
                    ...(worth && { value: r.proposal.value }),
                  })),
                )
              }
            >
              {accepted.length ? t("accept", { count: accepted.length }) : t("accept_none")}
            </button>
            {choose(chosen, "change-selected", t("move_selected"))}
            <p class="aside">{t("after")}</p>
          </>
        )}
        <p role="status" data-testid="result">
          {message}
        </p>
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
