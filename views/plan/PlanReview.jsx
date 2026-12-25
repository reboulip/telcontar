import { useEffect, useRef, useState } from "preact/hooks";
import { problem, translator } from "../shared/i18n.js";
import { folderOf, nameOf, Path, soft, Star, Waiting } from "../shared/parts.jsx";
import { Picker } from "../shared/Picker.jsx";
import { useView } from "../shared/useView.js";
import { PolicyReview } from "./PolicyReview.jsx";
import { targetsOf } from "./targets.js";

const WAITING = ["draft", "previewed"];
const EDITABLE = [...WAITING, "approved"];
const OPEN = [...EDITABLE, "applying"]; // past these, nothing is left to decide here
const OPEN_UP_TO = 50; // a larger plan shows its folders and their reasons, its documents folded
export const FOLLOW = { ms: 1500, times: 80 }; // after an approval, the page follows the work for two minutes
const PAGE = 200; // the documents of one folder drawn at once
const VERBS = ["move", "rename", "archive", "trash", "quarantine", "set_category", "write_file", "mkdir"];

// The page of a plan (`data` is the result of plan.preview) and of a policy (`kb.policy`). The user
// approves the reasons, folder by folder; each document is there to check and to correct. `undo` (the
// app only: a conversation cannot undo) takes an applied plan back.
export function PlanReview({ transport, undo }) {
  const view = useView(transport);
  const { envelope, message, busy, act, tell, reload } = view;
  const [note, setNote] = useState("");
  const [dragging, setDragging] = useState(false);
  const [undoing, setUndoing] = useState(false);
  const [refused, setRefused] = useState("");
  const seen = useRef(new Set()); // a folder a change emptied stays a choice
  const agreed = useRef(null); // the plan as the user read it: once applied, a preview finds its sources gone
  const looks = useRef(0); // how many times the page still looks at the plan it had approved
  useEffect(() => {
    if (!looks.current || !["approved", "applying"].includes(envelope?.data.state)) return undefined;
    looks.current -= 1;
    const timer = setTimeout(reload, FOLLOW.ms);
    return () => clearTimeout(timer);
  }, [envelope]);

  if (!envelope) return <Waiting message={message} />;
  const t = translator(envelope.lang);
  if (envelope.view === "policy") return <PolicyReview view={view} t={t} />;
  const { state } = envelope.data;
  const read = agreed.current;
  if (WAITING.includes(state) || (state === "approved" && read?.revision !== envelope.data.revision))
    agreed.current = envelope.data;
  const { changes, intents, truncated } = agreed.current || { changes: [], intents: [], truncated: false };
  const plan = { ...envelope.data, changes, intents, truncated };
  if (!EDITABLE.includes(state)) plan.checks = []; // they help to decide, and it is decided
  if (plan.rejected) plan.checks = plan.checks.filter((check) => check.code !== "policy_deviation"); // no agreement is asked any more

  const undoable = undo && ["applied", "partially_applied"].includes(plan.state);
  const takeBack = async () => {
    setUndoing(true);
    setRefused("");
    try {
      await undo();
      await reload();
    } catch (error) {
      setRefused(problem(error));
    }
    setUndoing(false);
  };
  const waits = WAITING.includes(plan.state) && !plan.rejected;
  const editable = EDITABLE.includes(plan.state) && !plan.truncated;
  const receiving = plan.changes.filter((c) => c.to && c.op !== "mkdir" && !c.to.startsWith(".tct/") && c.op !== "archive");
  const made = plan.changes.filter((c) => c.op === "mkdir" && c.to).map((c) => c.to);
  for (const folder of [...(plan.folders || []), ...made, ...receiving.map((c) => folderOf(c.to))])
    if (folder) seen.current.add(folder);
  const folders = [...seen.current].sort();
  const targets = targetsOf(plan.changes, plan.intents || [], editable ? folders : []);
  const filled = targets.filter((target) => target.rows.length || (!editable && target.made !== false));
  const empty = targets.filter((target) => !filled.includes(target));
  const explained = filled.some(
    ({ intent, rows }) => intent?.definition || intent?.why || rows.some((row) => row.reason && row.op !== "set_category"),
  );

  const amend = (changes) =>
    act("amend", { revision: plan.revision, remove: [], retarget: [], ...changes });
  const retarget = (seq, folder) => {
    if (seq === "") return; // something else than a line of the plan was dropped
    const change = plan.changes.find((c) => c.seq === Number(seq));
    if (folder && change?.op === "move" && change.to && folder !== folderOf(change.to))
      amend({ retarget: [{ seq: change.seq, dest_dir: folder }] });
  };
  const drags = transport.kind !== "bridge"; // Claude Desktop passes no drag to a view: the list moves a document there
  const shared = { t, drags, editable, busy, folders, retarget, setDragging, remove: (seqs) => amend({ remove: seqs }) };
  // A conversation unrolls the whole view: under a long plan the buttons would be screens away.
  const first = !drags && plan.changes.length > OPEN_UP_TO;
  const decision = (
    <div class={`decision${first ? " first" : ""}`}>
      {EDITABLE.includes(plan.state) && (
        <>
          <button
            class="yes"
            data-testid="approve"
            disabled={busy || !WAITING.includes(plan.state) || !plan.ok}
            onClick={async () => {
              looks.current = FOLLOW.times;
              const done = await act("approve", { confirm_token: plan.confirm_token }, t("plan.approved"));
              // `heard`: the model waits with plan_wait and gets the answer there.
              if (done && !done.heard) tell(t("plan.told_approved", { id: plan.plan_id }));
            }}
          >
            {t("plan.approve_apply")}
          </button>
          <p class="aside">{t(plan.ok ? "plan.reassure" : "plan.blocked")}</p>
          {!plan.rejected && (
            <div class="refuse">
              <input
                aria-label={t("plan.note")}
                placeholder={t("plan.note")}
                maxLength={500}
                value={note}
                onInput={(event) => setNote(event.currentTarget.value)}
              />
              <button
                class="no"
                data-testid="reject"
                disabled={busy}
                onClick={async () => {
                  const done = await act("reject", { revision: plan.revision, note }, t("plan.rejected"));
                  if (done && !done.heard) tell(t("plan.told_rejected", { id: plan.plan_id, note: note || "-" }));
                }}
              >
                {t("plan.reject")}
              </button>
            </div>
          )}
        </>
      )}
      {undoable && (
        <button type="button" data-testid="undo" disabled={undoing} onClick={takeBack}>
          {t("journal.undo")}
        </button>
      )}
      <p role="status" data-testid="result">
        {refused ||
          (OPEN.includes(plan.state) ? message : t(plan.state === "applied" && !undo ? "plan.done" : `plan.state_${plan.state}`))}
      </p>
    </div>
  );

  return (
    <>
      <h1 data-testid="title">{t.said(plan.title) || plan.plan_id}</h1>
      <p class={waits ? "awaits" : "muted"} data-testid="state">
        {waits && <Star />}
        {t(plan.rejected ? "plan.state_rejected" : `plan.state_${plan.state}`)}
      </p>
      {plan.rationale && <p class="lead">{plan.rationale}</p>}
      <p class="measure" data-testid="summary">
        {summary(agreed.current ? counted(targets, plan.changes) : plan.counts.ops, envelope.lang, t)}
      </p>
      {waits && plan.approval?.mode === "policy" && !plan.approval.required && (
        <p class="muted measure" data-testid="follows-rules">
          {t("plan.follows_rules")}
        </p>
      )}
      <Checks checks={plan.checks} t={t} />

      {first && decision}
      {filled.length > 0 && <h2>{t(explained ? "plan.where_why" : "plan.where")}</h2>}
      <div class={`targets${dragging ? " dragging" : ""}`} data-testid="tree-after" hidden={!filled.length}>
        {filled.map((target) => (
          <Target key={target.key} target={target} small={plan.changes.length <= OPEN_UP_TO} {...shared} />
        ))}
      </div>
      {empty.length > 0 && (
        <details class="fold" open={dragging || empty.length <= 6} data-testid="other-folders">
          <summary>{t("plan.other_folders", { count: empty.length })}</summary>
          <div class="targets">
            {empty.map((target) => (
              <Target key={target.key} target={target} {...shared} />
            ))}
          </div>
        </details>
      )}
      {plan.truncated && <p class="warn">{t("plan.truncated")}</p>}

      {!first && decision}
    </>
  );
}

// How many documents each operation touches.
function counted(targets, changes) {
  const count = {};
  const add = (op) => (count[op] = (count[op] || 0) + 1);
  for (const { kind, rows } of targets) if (kind !== "unchanged") 
    rows.forEach((row) => {
      add(row.op);
      if (row.renamed) add("rename");
    });
  changes.filter((c) => c.op === "mkdir" && c.outcome !== "skipped").forEach((c) => add(c.op));
  return count;
}

// "This plan moves 95 documents and creates 14 folders."
function summary(count, lang, t) {
  const parts = VERBS.filter((op) => count[op]).map((op) => t(`plan.does_${op}`, { count: count[op] }));
  if (!parts.length) return t("plan.does_nothing");
  return t("plan.does", { what: new Intl.ListFormat(lang).format(parts) });
}

// The checks, one line per kind: a plan of 90 archivings is one remark, not 90.
function Checks({ checks, t }) {
  const kinds = new Map();
  for (const check of checks) {
    const key = `${check.level}:${check.code}`;
    kinds.set(key, [...(kinds.get(key) || []), check]);
  }
  return (
    <ul class="checks" data-testid="checks">
      {[...kinds].sort().map(([key, found]) => {
        const said = t.code("plan.check_", found[0].code, { count: found.length });
        const places = [...new Set(found.map((c) => c.path || (found[0].code === "policy_deviation" ? "" : c.detail)))].filter(Boolean);
        return (
          <li key={key} class={found[0].level === "error" ? "error" : ""}>
            {places.length > 3 ? (
              <details style={{ display: "inline-block", verticalAlign: "top" }}>
                <summary>{said}</summary>
                <ul>
                  {places.map((place) => (
                    <li key={place}>{place}</li>
                  ))}
                </ul>
              </details>
            ) : (
              said + (places.length ? `${t("plan.colon")}${places.join(", ")}` : "")
            )}
          </li>
        );
      })}
    </ul>
  );
}

// One place of the plan: what it receives and why, then its documents. A document can be dropped on it.
function Target({ target, small, t, editable, retarget, setDragging, ...rest }) {
  const { kind, folder, rows, intent } = target;
  const [open, setOpen] = useState(Boolean(small));
  const [over, setOver] = useState(false);
  const [shown, setShown] = useState(PAGE);
  const drop = editable && kind === "folder" && folder && {
    onDragOver: (event) => {
      event.preventDefault();
      setOver(true);
    },
    onDragLeave: () => setOver(false),
    onDrop: (event) => {
      event.preventDefault();
      setOver(false);
      setDragging(false);
      retarget(event.dataTransfer.getData("text/plain"), folder);
    },
  };
  return (
    <section class={`target${over ? " over" : ""}`} data-testid={`tree-after:${folder || kind}`} {...drop}>
      <div>
        <h3 class="folder">{kind !== "folder" ? t(`plan.to_${kind}`) : folder ? <Path path={folder} /> : t("plan.root")}</h3>
        {target.made !== false && <p>{t("plan.new_folder")}</p>}
        {intent?.definition && <p>{intent.definition}</p>}
        {intent?.why && <p>{t("plan.because", { why: intent.why })}</p>}
        {intent?.unless.map((u, i) => (
          <p key={i}>{t(u.to ? "plan.unless" : "plan.unless_you", u)}</p>
        ))}
        {kind !== "folder" && <p>{t(`plan.about_${kind}`)}</p>}
      </div>
      {rows.length > 0 && (
        <div class="documents">
        <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
          <summary>{t("plan.receives", { count: rows.length })}</summary>
          {open && (
            <ul class="files">
              {rows.slice(0, shown).map((row) => (
                <File key={row.seq} row={row} t={t} editable={editable} retarget={retarget} setDragging={setDragging} {...rest} />
              ))}
            </ul>
          )}
          {open && rows.length > shown && (
            <button type="button" onClick={() => setShown(shown + PAGE)}>
              {t("plan.more", { count: rows.length - shown })}
            </button>
          )}
        </details>
        {!open && <p class="glimpse">{soft(glimpse(rows, t))}</p>}
        </div>
      )}
    </section>
  );
}

// The first documents of a folded folder: enough to see what kind it receives.
function glimpse(rows, t) {
  const names = rows.slice(0, 3).map((row) => nameOf(row.to || row.from || "")).join(", ");
  return rows.length > 3 ? t("plan.and_more", { names, count: rows.length - 3 }) : names;
}

function File({ row, t, drags, editable, busy, folders, retarget, remove, setDragging }) {
  const target = row.to || row.from || "";
  const name = nameOf(target) || row.op;
  const from = row.from && folderOf(row.from);
  const about = [
    row.from && nameOf(row.from) !== name && t("plan.was", { name: nameOf(row.from) }),
    row.reason && row.op !== "set_category" && t.code("plan.reason_", row.reason),
    row.op === "set_category" ? t("plan.in_place") : row.from && row.outcome !== "skipped" && (from ? t("plan.comes_from", { folder: from }) : t("plan.comes_from_root")),
  ].filter(Boolean);
  const movable = editable && row.op === "move" && row.to;
  return (
    <li
      data-testid={`op-${row.seq}`}
      draggable={Boolean(movable && drags)}
      onDragStart={(event) => {
        event.dataTransfer.setData("text/plain", row.seq);
        setDragging(true);
      }}
      onDragEnd={() => setDragging(false)}
    >
      <div>
        <bdi class={row.outcome === "failed" ? "error" : ""}>{soft(name)}</bdi>
        {about.length > 0 && <span class="muted">{about.join(", ")}</span>}
      </div>
      {editable && (
        <div class="change quietly">
          {movable && (
            <Picker
              label={`${t("plan.move_to")} ${name}`}
              testid={`move-${row.seq}`}
              placeholder={t("plan.move_to")}
              action={t("plan.move")}
              disabled={busy}
              options={folders
                .filter((folder) => folder !== folderOf(row.to))
                .map((folder) => ({ value: folder, label: folder }))}
              onPick={(folder) => retarget(row.seq, folder)}
            />
          )}
          <button
            class="plain"
            data-testid={`remove-${row.seq}`}
            aria-label={`${t("plan.remove")}: ${name}`}
            disabled={busy}
            onClick={() => remove(row.seqs)}
          >
            {t("plan.remove")}
          </button>
        </div>
      )}
    </li>
  );
}
