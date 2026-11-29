// One transport interface for the two places a view runs. No imports on purpose: Vite imports
// this file as a module, and htmx-alpine/build_inline.py inlines it as a classic script.
//
//   createTransport(env) -> { kind, loadPlan(), onPlan(cb), decide(plan, decision, excluded) }

export function detectMode(location) {
  // Only the local server puts a session token in the URL.
  return new URLSearchParams(location.search).has("t") ? "local" : "bridge";
}

export function createTransport({ App, location, fetch }) {
  return detectMode(location) === "local" ? localTransport(location, fetch) : bridgeTransport(App);
}

function fail(error, fallback) {
  const out = new Error((error && error.message) || fallback);
  out.code = (error && error.code) || "view_error";
  return out;
}

export function bridgeTransport(App) {
  const app = new App({ name: "tct-plan-view", version: "0.0.0" }, {});
  const listeners = [];
  let latest = null;
  let first;
  let abort;
  const initial = new Promise((resolve, reject) => {
    first = resolve;
    abort = reject;
  });
  initial.catch(() => {});
  // Set before connect(): the host may send the result right after the handshake.
  app.ontoolresult = (result) => {
    const data = result.structuredContent;
    if (result.isError) return abort(fail(data, "The tool call failed."));
    if (!data || !data.ops) return;
    latest = data;
    first(data);
    listeners.forEach((cb) => cb(data));
  };
  const connected = app.connect();
  return {
    kind: "bridge",
    async loadPlan() {
      await connected;
      return latest || initial;
    },
    onPlan(cb) {
      listeners.push(cb);
    },
    async decide(plan, decision, excluded) {
      await connected;
      const result = await app.callServerTool({
        name: "plan_decide",
        arguments: {
          plan_id: plan.plan_id,
          decision,
          confirm_token: plan.confirm_token,
          excluded_op_ids: excluded,
        },
      });
      if (result.isError) throw fail(result.structuredContent, "plan_decide failed.");
      return result.structuredContent;
    },
  };
}

export function localTransport(location, fetch) {
  const params = new URLSearchParams(location.search);
  const planId = params.get("plan");
  const token = encodeURIComponent(params.get("t"));
  const base = `/api/plan/${encodeURIComponent(planId)}`;
  async function call(url, init) {
    const response = await fetch(url, init);
    const body = await response.json();
    if (!response.ok) throw fail(body, `HTTP ${response.status}`);
    return body;
  }
  return {
    kind: "local",
    loadPlan: () => call(`${base}?t=${token}`),
    onPlan() {}, // the spike has no server push
    decide: (plan, decision, excluded) =>
      call(`${base}/decision?t=${token}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          confirm_token: plan.confirm_token,
          excluded_op_ids: excluded,
        }),
      }),
  };
}
