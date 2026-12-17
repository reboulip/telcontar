// One interface for the two places a view runs: inside an MCP client (bridge) and on the local
// page the daemon serves (local). Both give the same envelope { view, id, kb, lang, data }.
//
//   createTransport(env) -> { kind, load(), onData(cb), act(action, args), tell(text) }

const POLL_MS = 30_000; // the local page refreshes, which also keeps the daemon from idling out

export function createTransport(env) {
  // Only the daemon's link puts a token in the URL.
  return new URLSearchParams(env.location.search).has("t") ? localTransport(env) : bridgeTransport(env);
}

function fail(error, fallback) {
  const out = new Error((error && error.message) || fallback);
  out.code = (error && error.code) || "view_error";
  return out;
}

export function bridgeTransport({ page, App }) {
  const app = new App({ name: `tct-${page}`, version: "1" }, {});
  const listeners = [];
  let meta = null;
  let ready;
  let nothing;
  let failed = false;
  const opened = new Promise((resolve, reject) => {
    ready = resolve;
    nothing = reject;
  });
  opened.catch(() => {}); // load() reports it

  async function call(action, args = {}) {
    if (meta === null) await opened;
    const result = await app.callServerTool({
      name: `view_${page}`,
      arguments: { view: meta.view, id: meta.id, kb: meta.kb, token: meta.token, action, args },
    });
    if (result.isError) throw fail(result.structuredContent, "The call failed.");
    return result.structuredContent;
  }

  // Set before connect(): the host may send the result right after the handshake.
  app.ontoolresult = (result) => {
    const next = result._meta && result._meta["telcontar/view"];
    if (!next) {
      // A refused call, or a reply with nothing to show (a job that only started).
      if (meta === null) {
        failed = true;
        nothing(fail({ code: "nothing_to_review", message: "Nothing to review here." }));
      }
      return;
    }
    const again = meta !== null || failed;
    meta = next;
    ready();
    if (again) call("load").then((data) => listeners.forEach((cb) => cb(data)), () => {});
  };
  const connected = app.connect();
  return {
    kind: "bridge",
    async load() {
      await connected;
      return call("load");
    },
    onData(cb) {
      listeners.push(cb);
    },
    act: call,
    // A message in the conversation, as the user: the model goes on after a gesture in the view.
    tell: (text) =>
      Promise.resolve()
        .then(() => app.sendMessage({ role: "user", content: [{ type: "text", text }] }))
        .catch(() => {}), // a host that refuses messages: the user writes in the chat
  };
}

export function localTransport({ location, history, fetch }) {
  const [, , view, id] = location.pathname.split("/");
  const token = new URLSearchParams(location.search).get("t");
  // The token leaves the address bar and the browser history at once.
  if (history) history.replaceState(null, "", location.pathname);
  const base = `/api/${view}/${id}`;

  async function call(url, init = {}) {
    const response = await fetch(url, {
      ...init,
      headers: { ...init.headers, "X-Tct-Token": token },
    });
    const body = await response.json();
    if (!response.ok) throw fail(body, `HTTP ${response.status}`);
    return body;
  }

  const load = () => call(base);
  return {
    kind: "local",
    load,
    onData(cb) {
      setInterval(() => load().then(cb, () => {}), POLL_MS);
    },
    act: (action, args = {}) =>
      call(`${base}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ args }),
      }),
    tell: async () => {}, // the page cannot reach the conversation: the model waits with plan_wait
  };
}
