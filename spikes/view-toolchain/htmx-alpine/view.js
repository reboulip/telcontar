// Alpine holds the state; htmx only provides the click trigger and the swap of the result.
// Inlined after adapter.js and tree.js by build_inline.py.
const transport = createTransport({
  App: window.TctExtApps.App,
  location: window.location,
  fetch: window.fetch.bind(window),
});
let component;

function show(text) {
  const holder = document.createElement("span");
  holder.textContent = text; // escape before htmx parses it
  window.htmx.swap("#result", holder.outerHTML, { swapStyle: "innerHTML" });
}

// htmx speaks HTTP and HTML; a tool call does neither. Cancel its request and do ours.
document.addEventListener("htmx:confirm", async (event) => {
  const decision = event.detail.elt.dataset.decision;
  if (!decision) return;
  event.preventDefault();
  try {
    const out = await transport.decide(component.plan, decision, component.excludedIds());
    component.decided = true;
    show(`Plan ${out.state}. Excluded: ${out.excluded_op_ids.join(", ") || "none"}.`);
  } catch (error) {
    show(`${error.code}: ${error.message}`);
  }
});

function rows(tree, editable) {
  if (!tree) return [];
  return flatten(tree).map((row) => ({
    ...row,
    indent: `margin-left: ${row.depth * 14}px`,
    drag: editable && row.type === "file" ? "true" : false,
  }));
}

document.addEventListener("alpine:init", () => {
  window.Alpine.data("planReview", () => ({
    plan: null,
    after: null,
    edits: [],
    excluded: [],
    decided: false,

    init() {
      component = this;
      const load = (plan) => {
        this.plan = plan;
        this.after = plan.tree.after;
        this.edits = [];
        this.excluded = [];
        this.decided = false;
        show("");
      };
      transport.onPlan(load);
      transport.loadPlan().then(load, (error) => show(`${error.code}: ${error.message}`));
    },

    get title() {
      return this.plan ? `${this.plan.plan_id} (${transport.kind})` : "Loading plan...";
    },
    get summary() {
      if (!this.plan) return "";
      const s = this.plan.summary;
      return `${s.ops} ops, ${s.deviations} deviation(s), ${s.below_threshold} below threshold`;
    },
    get checks() {
      if (!this.plan) return [];
      return Object.entries(this.plan.checks)
        .filter(([, values]) => values.length)
        .map(([name, values]) => `${name}: ${values.length}`);
    },
    get ops() {
      if (!this.plan) return [];
      return this.plan.ops.map((op) => ({
        ...op,
        testid: `include-${op.op_id}`,
        label: `Include ${op.op_id}`,
        included: !this.excluded.includes(op.op_id),
        target: op.new_path || "(trash)",
        why: `${op.reason} (${Math.round(op.confidence * 100)} %)`,
        tone: op.conformance === "conforms" ? "" : "warn",
      }));
    },
    get beforeRows() {
      return rows(this.plan && this.plan.tree.before, false);
    },
    get afterRows() {
      return rows(this.after, !this.decided);
    },
    get hasEdits() {
      return this.edits.length > 0;
    },
    get approveLocked() {
      return !this.plan || this.decided || this.hasEdits;
    },
    get rejectLocked() {
      return !this.plan || this.decided;
    },

    excludedIds() {
      return [...this.excluded];
    },
    toggle(id) {
      this.excluded = this.excluded.includes(id)
        ? this.excluded.filter((x) => x !== id)
        : [...this.excluded, id];
    },
    dragStart(event, row) {
      event.dataTransfer.setData("text/plain", row.path);
    },
    dragOver(event, row) {
      if (this.decided || row.type !== "dir") return;
      event.preventDefault();
      event.currentTarget.classList.add("over");
    },
    dragLeave(event) {
      event.currentTarget.classList.remove("over");
    },
    drop(event, row) {
      if (this.decided || row.type !== "dir") return;
      event.preventDefault();
      this.dragLeave(event);
      const from = event.dataTransfer.getData("text/plain");
      const next = moveFile(JSON.parse(JSON.stringify(this.after)), from, row.path);
      if (!next) return;
      this.after = next;
      this.edits = [...this.edits, `${from} -> ${row.path || "(root)"}`];
    },
    resetEdits() {
      this.after = this.plan.tree.after;
      this.edits = [];
    },
  }));
});
