import { Star, Waiting } from "../shared/parts.jsx";

// The rules of one policy version (`data` is the result of kb.policy), and its approval.
export function PolicyReview({ view, t }) {
  const { envelope, message, busy, act } = view;
  const data = envelope.data;
  const policy = data.policy;
  if (!policy) return <Waiting message={message || t("policy.none")} />;
  const list = (values) =>
    values?.length ? values.map((value) => t.code("policy.when_", value)).join(", ") : t("policy.nothing");
  const inForce = data.approved === data.version;
  const waits = !inForce && ["proposed", "approved"].includes(policy.status);
  const rows = [
    ...(policy.structure // absent: a naming convention approved alone
      ? [
          ["taxonomy", t("policy.version", { version: policy.structure.taxonomy_version })],
          ["placement_min", t.percent(policy.thresholds.placement_min_confidence)],
        ]
      : []),
    ["naming", policy.naming ? <code>{policy.naming.pattern}</code> : t("policy.nothing")],
    ...(policy.naming ? [["rename_min", t.percent(policy.thresholds.rename_min_confidence)]] : []),
    ["trash", list(policy.trash_criteria)],
    ["quarantine", list(policy.quarantine_criteria)],
    ["archive", list(policy.archive_criteria)],
    ["sample", t("policy.sample_value", { share: t.percent(policy.control_sample) })],
  ];
  return (
    <>
      <h1 data-testid="title">{t("policy.title")}</h1>
      <p class={waits ? "awaits" : "muted"} data-testid="state">
        {waits && <Star />}
        {t(inForce ? "policy.in_force" : `policy.status_${policy.status}`)}
      </p>
      {policy.rationale && <p class="lead">{t.said(policy.rationale)}</p>}
      <p class="measure">{t("policy.explain")}</p>
      <dl class="rules">
        {rows.map(([key, value]) => (
          <div key={key}>
            <dt>{t(`policy.${key}`)}</dt>
            <dd data-testid={key}>{value}</dd>
          </div>
        ))}
      </dl>
      <div class="decision" hidden={!waits && !message}>
        <button
          class="yes"
          data-testid="approve"
          hidden={!waits}
          disabled={busy || !waits}
          onClick={() => act("approve", { digest: data.digest }, t("policy.approved"))}
        >
          {t("policy.approve")}
        </button>
        <p class="aside">{t("policy.revocable")}</p>
        <p role="status" data-testid="result">
          {message}
        </p>
      </div>
    </>
  );
}
