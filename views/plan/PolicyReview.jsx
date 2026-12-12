// The rules of one policy version (`data` is the result of kb.policy), and its approval.
export function PolicyReview({ view, t }) {
  const { envelope, message, busy, act } = view;
  const data = envelope.data;
  const policy = data.policy;
  if (!policy) return <p data-testid="result">{message || t("policy.none")}</p>;
  const list = (values) => (values?.length ? values.join(", ") : t("policy.nothing"));
  const inForce = data.approved === data.version;
  const rows = [
    ["taxonomy", `v${policy.structure.taxonomy_version}`],
    ["naming", policy.naming?.pattern || t("policy.nothing")],
    ["placement_min", policy.thresholds.placement_min_confidence],
    ["rename_min", policy.thresholds.rename_min_confidence],
    ["trash", list(policy.trash_criteria)],
    ["quarantine", list(policy.quarantine_criteria)],
    ["archive", list(policy.archive_criteria)],
    ["sample", `${Math.round(policy.control_sample * 100)} %`],
  ];
  return (
    <>
      <h1 data-testid="title">{t("policy.title", { version: data.version })}</h1>
      {policy.rationale && <p>{policy.rationale}</p>}
      <p class="muted" data-testid="state">
        {t(inForce ? "policy.in_force" : `policy.status_${policy.status}`)}
      </p>
      <p>{t("policy.explain")}</p>
      <table>
        <tbody>
          {rows.map(([key, value]) => (
            <tr key={key}>
              <td colSpan={2}>{t(`policy.${key}`)}</td>
              <td colSpan={2} data-testid={key}>
                {value}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div class="actions">
        <button
          data-testid="approve"
          disabled={busy || inForce || !["proposed", "approved"].includes(policy.status)}
          onClick={() => act("approve", { digest: data.digest }, t("policy.approved"))}
        >
          {t("common.approve")}
        </button>
      </div>
      <p role="status" data-testid="result">
        {message}
      </p>
    </>
  );
}
