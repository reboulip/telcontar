import { useState } from "preact/hooks";
import { loading, translator } from "../shared/i18n.js";
import { Picker } from "../shared/Picker.jsx";
import { useView } from "../shared/useView.js";

// `data` is the result of review.get: the least sure rows first.
export function BatchReview({ transport }) {
  const { envelope, message, busy, act } = useView(transport);
  const [picked, setSelected] = useState(null); // null: what the list preselects

  if (!envelope) return <p data-testid="result">{message || loading()}</p>;
  const say = translator(envelope.lang);
  const data = envelope.data;
  // the same list shows where to file a document, what a document is still worth, or which
  // proposed bundles to validate (a row is then a bundle: its id, its document to read)
  const worth = data.kind === "capitalisation";
  const area = { capitalisation: "capitalise", bundles: "bundles" }[data.kind] || "review";
  const t = (key, values) => say(key.replace("review.", `${area}.`), values);
  const label = (value) =>
    area !== "review"
      ? say(`${area}.${value}`)
      : data.options.find((o) => o.value === value)?.label || value;
  const options = data.options.map((o) => ({ value: o.value, label: label(o.value) }));
  const open = data.rows.filter((row) => !row.decided);
  // the sure bundles come checked: validating them is one gesture
  const selected =
    picked ?? new Set(open.filter((r) => r.proposal?.stage === "sure").map((r) => r.doc_id));
  const chosen = open.filter((row) => selected.has(row.doc_id));
  const accepted = chosen.filter((row) => row.proposal);

  const decide = async (decisions) => {
    if (await act("decide", { decisions }, t("review.saved", { count: decisions.length })))
      setSelected(null);
  };
  const changeTo = (rows, value) =>
    decide(rows.map((row) => ({ doc_id: row.doc_id, action: "change", value })));
  const toggle = (id) => {
    const next = new Set(selected);
    if (!next.delete(id)) next.add(id);
    setSelected(next);
  };
  const choose = (rows, testid, label) => (
    <Picker
      label={label}
      testid={testid}
      placeholder={t("review.move_to")}
      action={t("review.file")}
      disabled={busy || !rows.length}
      options={options}
      onPick={(value) => changeTo(rows, value)}
    />
  );

  return (
    <>
      <h1 data-testid="title">{t("review.title")}</h1>
      <p data-testid="summary">
        {t("review.summary", { open: open.length, shown: data.rows.length, total: data.total })}
      </p>
      <div class="actions">
        <button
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
          {t("review.accept", { count: accepted.length })}
        </button>
        {choose(chosen, "change-selected", t("review.move_selected"))}
      </div>
      <table>
        <thead>
          <tr>
            <th>
              <input
                type="checkbox"
                aria-label={t("review.all")}
                data-testid="all"
                checked={open.length > 0 && chosen.length === open.length}
                onChange={() =>
                  setSelected(
                    new Set(chosen.length === open.length ? [] : open.map((r) => r.doc_id)),
                  )
                }
              />
            </th>
            <th>{t("review.confidence")}</th>
            <th>{t("review.document")}</th>
            <th>{t("review.proposal")}</th>
            <th>{t("review.decision")}</th>
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row) => (
            <tr key={row.doc_id} data-testid={`row-${row.doc_id}`}>
              <td>
                {!row.decided && (
                  <input
                    type="checkbox"
                    aria-label={row.path}
                    data-testid={`select-${row.doc_id}`}
                    checked={selected.has(row.doc_id)}
                    onChange={() => toggle(row.doc_id)}
                  />
                )}
              </td>
              <td>{row.proposal?.confidence != null && row.proposal.confidence.toFixed(2)}</td>
              <td>
                {row.path}
                {row.title && <div class="muted">{row.title}</div>}
              </td>
              <td>
                {row.proposal ? label(row.proposal.value) : "–"}
                {row.proposal?.stage && (
                  <div class="muted">
                    {area !== "review" ? say(`${area}.${row.proposal.stage}`) : row.proposal.stage}
                  </div>
                )}
                {row.note && <div class="muted">{row.note}</div>}
                {row.alternatives.map((other) => (
                  <div key={other.label} class="muted">
                    {data.kind === "bundles" && `${say(`bundle.${other.value}`)}: `}
                    <bdi>{other.label}</bdi>
                  </div>
                ))}
              </td>
              <td>
                {row.decided && <div>✓ {label(row.decided)}</div>}
                {(!row.decided || worth) &&
                  // a disposition can be changed until the plan is made
                  choose([row], `change-${row.doc_id}`, `${t("review.move_to")} ${row.path}`)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p role="status" data-testid="result">
        {message}
      </p>
    </>
  );
}
