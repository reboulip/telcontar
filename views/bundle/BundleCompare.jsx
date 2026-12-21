import { useState } from "preact/hooks";
import { loading, translator } from "../shared/i18n.js";
import { useView } from "../shared/useView.js";

const ROLES = ["canonical", "complementary", "superseded", "duplicate"];

// `data` is the result of bundle.get.
export function BundleCompare({ transport }) {
  const { envelope, message, busy, act } = useView(transport);
  const [picked, setPicked] = useState({}); // doc_id -> role the user chose, not saved yet

  if (!envelope) return <p data-testid="result">{message || loading()}</p>;
  const say = translator(envelope.lang);
  const t = (key, values) => say(`bundle.${key}`, values);
  const data = envelope.data;
  const role = (member) => picked[member.doc_id] || member.role;
  const canonical = data.members.filter((m) => role(m) === "canonical");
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
    const members = data.members.map((m) => ({
      doc: m.doc_id,
      role: role(m),
      why: m.why || "",
      content_id: m.content_id || undefined,
    }));
    if (await act("save", { members, relations, status }, t("saved"))) setPicked({});
  };

  return (
    <>
      <h1 data-testid="title">{data.subject || t("title")}</h1>
      <p data-testid="status">{t(data.status)}</p>
      {data.synthesis && <p dir="auto">{data.synthesis}</p>}
      {data.text_withheld && <p class="warn">{t("withheld")}</p>}
      <table>
        <thead>
          <tr>
            <th class="wide">{t("document")}</th>
            <th>{t("date")}</th>
            <th>{t("version")}</th>
            <th>{t("role")}</th>
            <th>{t("action")}</th>
          </tr>
        </thead>
        <tbody>
          {data.members.map((member) => (
            <tr key={member.doc_id} data-testid={`row-${member.doc_id}`}>
              <td class="wide">
                <bdi>{member.path}</bdi>
                {member.title && <div class="muted">{member.title}</div>}
                {member.why && <div class="muted">{member.why}</div>}
              </td>
              <td>{member.date}</td>
              <td>{member.version}</td>
              <td>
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
              </td>
              <td>{t(member.action)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {canonical.length !== 1 && (
        <p class="warn" data-testid="one">
          {t("one_canonical")}
        </p>
      )}
      <div class="actions">
        {[
          ["save", data.status],
          ["validate", "validated"],
          ["reject", "rejected"],
        ].map(([name, status]) => (
          <button
            key={name}
            data-testid={name}
            // no one vouches for a text they cannot read
            disabled={
              busy || canonical.length !== 1 || (data.text_withheld && status === "validated")
            }
            onClick={() => save(status)}
          >
            {t(name)}
          </button>
        ))}
      </div>
      <p class="muted">{t("by_plan")}</p>
      {data.relations.length > 0 && (
        <>
          <h2>{t("relations")}</h2>
          <ul>
            {data.relations.map((link) => (
              <li key={link.id}>
                <bdi>{path(link.from)}</bdi> — {t(link.type)} → <bdi>{path(link.to)}</bdi>
                {link.evidence.map(
                  (e, i) =>
                    e.quote && (
                      <div key={i} class="muted" dir="auto">
                        «{e.quote}»
                      </div>
                    ),
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      {data.contradictions.length > 0 && <h2>{t("contradictions")}</h2>}
      {data.others > 0 && (
        <p class="muted" data-testid="others">
          {t("others", { count: data.others })}
        </p>
      )}
      {data.contradictions.map((clash) => (
        <Clash
          key={clash.id}
          clash={clash}
          t={t}
          disabled={busy || data.text_withheld}
          onResolve={(decision) => act("resolve", { id: clash.id, ...decision }, t("saved"))}
        />
      ))}
      <p role="status" data-testid="result">
        {message}
      </p>
    </>
  );
}

function Clash({ clash, t, disabled, onResolve }) {
  const [choice, setChoice] = useState("");
  const [why, setWhy] = useState("");
  const settled = clash.status === "resolved";
  const options = [...clash.kus.map((ku) => [ku.id, ku.statement || ku.id]), ["both", t("both")]];
  return (
    <fieldset data-testid={`clash-${clash.id}`} disabled={disabled}>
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
          />{" "}
          <span dir="auto">{label}</span>
          {value === clash.proposed_winner && <span class="muted"> ({t("proposed_winner")})</span>}
          {settled && value === (clash.winner || "both") && <strong> ✓</strong>}
        </label>
      ))}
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
    </fieldset>
  );
}
