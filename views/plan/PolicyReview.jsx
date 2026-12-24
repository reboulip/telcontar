import { useRef } from "preact/hooks";
import { nameOf, Star, Waiting } from "../shared/parts.jsx";

// The rules of one policy version (`data` is the result of kb.policy), and its approval.
export function PolicyReview({ view, t }) {
  const { envelope, message, busy, act, tell } = view;
  const kept = useRef(null); // what "Approve and rename" started: the next reload does not have it
  if (envelope.then) kept.current = envelope.then;
  const report = kept.current;
  const data = envelope.data;
  const policy = data.policy;
  if (!policy) return <Waiting message={message || t("policy.none")} />;
  const list = (values) =>
    values?.length ? values.map((value) => t.code("policy.when_", value)).join(", ") : t("policy.nothing");
  const inForce = data.approved === data.version;
  const waits = !inForce && ["proposed", "approved"].includes(policy.status);
  const names = report ? report.least_sure : data.examples || [];
  const aside = Object.entries((report || data).left_aside || {});
  const said = ({ then }) => {
    if (then.approval_required) return t("policy.rename_waits");
    return then.renames ? t("policy.renaming", { count: then.renames }) : t("policy.approved");
  };
  const approve = async () => {
    if (!data.to_rename) return act("approve", { digest: data.digest }, t("policy.approved"));
    const done = await act("rename", { digest: data.digest }, said);
    if (done?.then.job_id) tell(t("policy.told", { count: done.then.renames, job: done.then.job_id }));
  };
  const rows = [
    ...(policy.structure // absent: a naming convention approved alone
      ? [
          ["taxonomy", t("policy.version", { version: policy.structure.taxonomy_version })],
          ["placement_min", t.percent(policy.thresholds.placement_min_confidence)],
        ]
      : []),
    ["naming", policy.naming ? <code>{policy.naming.pattern}</code> : t("policy.nothing")],
    ...(policy.naming ? [["rename_min", t.percent(policy.thresholds.rename_min_confidence)]] : []),
    ...(names.length
      ? [
          [
            report ? "least_sure" : "examples",
            <ul class="names">
              {names.map(({ path, name }) => (
                <li key={path}>
                  {nameOf(path)} → {name}
                </li>
              ))}
            </ul>,
          ],
        ]
      : []),
    ...(aside.length ? [["aside", aside.map(([why, count]) => t(`policy.${why}`, { count })).join(", ")]] : []),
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
          onClick={approve}
        >
          {data.to_rename ? t("policy.approve_rename", { count: data.to_rename }) : t("policy.approve")}
        </button>
        <p class="aside">{t("policy.revocable")}</p>
        <p role="status" data-testid="result">
          {message}
        </p>
      </div>
    </>
  );
}
