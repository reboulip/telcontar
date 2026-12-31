import { useState } from "preact/hooks";
import { translator } from "../shared/i18n.js";
import { Going, Moved, useMoved } from "../shared/Moved.jsx";
import { Path, Star, Waiting } from "../shared/parts.jsx";
import { useView } from "../shared/useView.js";

const ROLES = ["canonical", "complementary", "superseded", "duplicate"];

// `data` is the result of bundle.get. The document to read comes first, then what becomes of the others.
export function BundleCompare({ transport, moves }) {
  const { envelope, message, busy: saving, act, reload } = useView(transport);
  const moved = useMoved(moves, reload);
  const busy = saving || moved.moving;
  const [picked, setPicked] = useState({}); // doc_id -> role the user chose, not saved yet

  if (!envelope) return <Waiting message={message} />;
  const say = translator(envelope.lang);
  const t = (key, values) => say(`bundle.${key}`, values);
  const data = envelope.data;
  const role = (member) => picked[member.doc_id] || member.role;
  const canonical = data.members.filter((m) => role(m) === "canonical");
  // the order the server gave, so that a row does not jump away while its role changes
  const members = [...data.members].sort((a, b) => ROLES.indexOf(a.role) - ROLES.indexOf(b.role));
  const path = (id) => data.members.find((m) => m.doc_id === id)?.path || id;

  const save = async (status) => {
    const lead = canonical[0].doc_id;
    // "superseded" needs to say by what: by the one to read
    const added = data.members
      .filter(
        (m) =>
          role(m) === "superseded" &&
          !data.relations.some((r) => r.type === "SUPERSEDES" && r.to === m.doc_id),
      )
      .map((m) => ({ type: "SUPERSEDES", from: lead, to: m.doc_id }));
    const relations = status === "rejected" ? [] : added; // a "no" records no new link
    // content_id: the text this person was shown; a change since refuses the validation
    const sent = data.members.map((m) => ({
      doc: m.doc_id,
      role: role(m),
      why: m.why || "",
      content_id: m.content_id || undefined,
    }));
    const next = await act("save", { members: sent, relations, status }, t("saved"));
    if (!next) return;
    setPicked({});
    moved.start(next.then);
  };
  const waits = data.status === "proposed";
  const changed = Object.keys(picked).length > 0;
  // what validating moves: by the roles on screen; `gone`, the old versions already
  // archived and what another bundle keeps do not
  const going = (name) =>
    data.members.filter(
      (m) => role(m) === name && m.action !== "gone" && !(m.role === name && m.action === "keep"),
    ).length;
  const [trash, archive] = [going("duplicate"), going("superseded")];
  const left = data.status === "validated" && trash + archive > 0; // validated before, or undone: its files wait
  const button = (name, status, look) => (
    <button
      class={look}
      data-testid={name}
      hidden={name !== "save" && status === data.status && !changed && !(left && status === "validated")} // decided already
      // no one vouches for a text they cannot read
      disabled={busy || canonical.length !== 1 || (data.text_withheld && status === "validated")}
      onClick={() => save(status)}
    >
      {t(name === "validate" && left && !changed ? "move" : name)}
    </button>
  );

  return (
    <>
      <h1 class="name" data-testid="title">
        {data.subject || t("title")}
      </h1>
      <p class={waits ? "awaits" : "muted"} data-testid="status">
        {waits && <Star />}
        {t(data.status)}
      </p>
      {data.synthesis && (
        <p class="lead" dir="auto">
          {data.synthesis}
        </p>
      )}
      {data.text_withheld && <p class="notice">{t("withheld")}</p>}
      <h2>{t("which")}</h2>
      <ul class="rows members">
        {members.map((member) => {
          const about = [
            member.title && !member.path.includes(member.title) && member.title,
            member.date && say.day(member.date),
            member.version && !member.path.includes(member.version) && t("version", { version: member.version }),
          ].filter(Boolean);
          return (
            <li key={member.doc_id} data-testid={`row-${member.doc_id}`}>
              <div class={`what${role(member) === "canonical" ? " to-read" : ""}`}>
                <Path path={member.path} />
                {about.length > 0 && <span class="muted">{about.join(", ")}</span>}
                {member.why && <span class="muted">{member.why}</span>}
              </div>
              <div class="role">
                <select
                  aria-label={`${t("role")}: ${member.path}`}
                  data-testid={`role-${member.doc_id}`}
                  disabled={busy}
                  value={role(member)}
                  onChange={(e) => setPicked({ ...picked, [member.doc_id]: e.currentTarget.value })}
                >
                  {ROLES.map((r) => (
                    <option key={r} value={r}>
                      {t(r)}
                    </option>
                  ))}
                </select>
                {/* the server says what a role does: unknown until it is saved */}
                <span class="muted">{picked[member.doc_id] ? "" : t(member.action)}</span>
              </div>
            </li>
          );
        })}
      </ul>
      {canonical.length !== 1 && (
        <p class="warn" data-testid="one">
          {t("one_canonical")}
        </p>
      )}
      {data.contradictions.length > 0 && <h2>{t("contradictions")}</h2>}
      {data.contradictions.map((clash) => (
        <Clash
          key={clash.id}
          clash={clash}
          t={t}
          disabled={busy || data.text_withheld}
          onResolve={(decision) => act("resolve", { id: clash.id, ...decision }, t("saved"))}
        />
      ))}
      {data.others > 0 && (
        <p class="muted" data-testid="others">
          {t("others", { count: data.others })}
        </p>
      )}
      {data.relations.length > 0 && (
        <details class="fold" open={data.relations.length <= 3}>
          <summary>{t("relations")}</summary>
          <ul class="rows">
            {data.relations.map((link) => (
              <li key={link.id}>
                <div class="what">
                  <Path path={path(link.from)} />
                  <div>
                    <span class="muted">{t(link.type)} </span>
                    <Path path={path(link.to)} />
                  </div>
                  {link.evidence.map(
                    (e, i) =>
                      e.quote && (
                        <q key={i} class="muted" dir="auto">
                          {e.quote}
                        </q>
                      ),
                  )}
                </div>
              </li>
            ))}
          </ul>
        </details>
      )}
      <div class={waits || changed || left ? "decision" : "decision settled"}>
        {button("validate", "validated", "yes")}
        {button("reject", "rejected", "no")}
        <span hidden={!changed || !waits}>{button("save", data.status)}</span>
        {(data.status !== "validated" || changed || left) && (
          <p class="aside">
            <Going say={say} trash={trash} archive={archive} />
          </p>
        )}
        <p role="status" data-testid="result">
          {!moved.state && message}
        </p>
        <Moved say={say} moved={moved} moves={moves} />
      </div>
    </>
  );
}

function Clash({ clash, t, disabled, onResolve }) {
  const [choice, setChoice] = useState("");
  const [why, setWhy] = useState("");
  const settled = clash.status === "resolved";
  const options = [...clash.kus.map((ku) => [ku.id, ku.statement || ku.id]), ["both", t("both")]];
  return (
    <fieldset class="clash" data-testid={`clash-${clash.id}`} disabled={disabled}>
      <legend dir="auto">{clash.why}</legend>
      {options.map(([value, label]) => (
        <label key={value} class="choice">
          <input
            type="radio"
            name={clash.id}
            value={value}
            data-testid={`pick-${value}`}
            checked={choice === value}
            onChange={() => setChoice(value)}
          />
          <span>
            <span dir="auto">{label}</span>
            {value === clash.proposed_winner && !settled && <span class="muted"> ({t("proposed_winner")})</span>}
            {settled && value === (clash.winner || "both") && <span class="muted"> ({t("settled")})</span>}
          </span>
        </label>
      ))}
      <div class="settle">
        <input
          aria-label={t("why")}
          placeholder={t("why")}
          data-testid={`why-${clash.id}`}
          value={why}
          maxLength={2000}
          onInput={(e) => setWhy(e.currentTarget.value)}
        />
        <button
          data-testid={`settle-${clash.id}`}
          disabled={!choice || !why.trim()}
          onClick={() =>
            onResolve(
              choice === "both"
                ? { outcome: "both_valid", justification: why }
                : { outcome: "winner", winner: choice, justification: why },
            )
          }
        >
          {t("settle")}
        </button>
      </div>
    </fieldset>
  );
}
