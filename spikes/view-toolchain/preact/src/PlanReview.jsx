import { useEffect, useState } from "preact/hooks";
import { moveFile } from "../../shared/tree.js";
import { Tree } from "./Tree.jsx";

export function PlanReview({ transport }) {
  const [plan, setPlan] = useState(null);
  const [after, setAfter] = useState(null);
  const [edits, setEdits] = useState([]);
  const [excluded, setExcluded] = useState([]);
  const [message, setMessage] = useState("");
  const [decided, setDecided] = useState(false);

  useEffect(() => {
    const show = (next) => {
      setPlan(next);
      setAfter(next.tree.after);
      setEdits([]);
      setExcluded([]);
      setDecided(false);
    };
    transport.onPlan(show);
    transport.loadPlan().then(show, (error) => setMessage(`${error.code}: ${error.message}`));
  }, [transport]);

  if (!plan) return <p data-testid="result">{message || "Loading plan..."}</p>;

  const move = (from, dir) => {
    const next = moveFile(after, from, dir);
    if (!next) return;
    setAfter(next);
    setEdits([...edits, `${from} -> ${dir || "(root)"}`]);
  };
  const reset = () => {
    setAfter(plan.tree.after);
    setEdits([]);
  };
  const toggle = (id) =>
    setExcluded(excluded.includes(id) ? excluded.filter((x) => x !== id) : [...excluded, id]);
  const decide = async (decision) => {
    try {
      const out = await transport.decide(plan, decision, excluded);
      setDecided(true);
      setMessage(`Plan ${out.state}. Excluded: ${out.excluded_op_ids.join(", ") || "none"}.`);
    } catch (error) {
      setMessage(`${error.code}: ${error.message}`);
    }
  };
  const { summary, checks } = plan;

  return (
    <>
      <h1 data-testid="title">
        {plan.plan_id} ({transport.kind})
      </h1>
      <p data-testid="summary">
        {summary.ops} ops, {summary.deviations} deviation(s), {summary.below_threshold} below
        threshold
      </p>
      <ul class="warn" data-testid="checks">
        {Object.entries(checks)
          .filter(([, values]) => values.length)
          .map(([name, values]) => (
            <li key={name}>
              {name}: {values.length}
            </li>
          ))}
      </ul>
      <table>
        <thead>
          <tr>
            <th>In</th>
            <th>Op</th>
            <th>From</th>
            <th>To</th>
            <th>Why</th>
          </tr>
        </thead>
        <tbody>
          {plan.ops.map((op) => (
            <tr key={op.op_id}>
              <td>
                <input
                  type="checkbox"
                  aria-label={`Include ${op.op_id}`}
                  data-testid={`include-${op.op_id}`}
                  checked={!excluded.includes(op.op_id)}
                  onChange={() => toggle(op.op_id)}
                />
              </td>
              <td>{op.op}</td>
              <td>{op.path}</td>
              <td>{op.new_path || "(trash)"}</td>
              <td class={op.conformance === "conforms" ? "" : "warn"}>
                {op.reason} ({Math.round(op.confidence * 100)} %)
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div class="trees">
        <section>
          <h2>Before</h2>
          <Tree id="tree-before" tree={plan.tree.before} />
        </section>
        <section>
          <h2>After (drag a file onto a folder)</h2>
          <Tree id="tree-after" tree={after} onMove={decided ? undefined : move} />
        </section>
      </div>
      {edits.length > 0 && (
        <div class="warn">
          <ul data-testid="edits">
            {edits.map((edit) => (
              <li key={edit}>{edit}</li>
            ))}
          </ul>
          Approval is blocked: edits are not part of the plan yet.{" "}
          <button data-testid="reset-edits" onClick={reset}>
            Reset edits
          </button>
        </div>
      )}
      <div class="actions">
        <button
          data-testid="approve"
          disabled={decided || edits.length > 0}
          onClick={() => decide("approve")}
        >
          Approve
        </button>
        <button data-testid="reject" disabled={decided} onClick={() => decide("reject")}>
          Reject
        </button>
      </div>
      <p role="status" data-testid="result">
        {message}
      </p>
    </>
  );
}
