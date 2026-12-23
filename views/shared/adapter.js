// One interface for the places a view runs: inside an MCP client (bridge), on the local page the
// daemon serves (local) and in the app (app). All give the same envelope { view, id, kb, lang, data }.
//
//   createTransport(env) -> { kind, load(), onData(cb) -> stop(), act(action, args), tell(text) }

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

// A strict client refuses the fonts of the style sheet (`font-src`). Their bytes are in the page
// already: this hands them to the browser without a request.
function useOwnFonts() {
  if (!globalThis.FontFace) return;
  for (const sheet of document.styleSheets)
    for (const { type, style } of sheet.cssRules) {
      const bytes = type === CSSRule.FONT_FACE_RULE && style.getPropertyValue("src").match(/base64,([^"')]+)/)?.[1];
      if (!bytes) continue;
      const family = style.getPropertyValue("font-family").replace(/["']/g, "");
      const weight = style.getPropertyValue("font-weight");
      document.fonts.add(new FontFace(family, Uint8Array.from(atob(bytes), (c) => c.charCodeAt(0)), { weight }));
    }
}

export function bridgeTransport({ page, App }) {
  useOwnFonts();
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
      return () => listeners.splice(listeners.indexOf(cb) >>> 0, 1);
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
      const timer = setInterval(() => load().then(cb, () => {}), POLL_MS);
      return () => clearInterval(timer);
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

// A view in the app page: the app's session calls view.load and view.act as the user, for any
// view of any base. `call(method, params)` comes from the session (views/app/session.js).
export function appTransport({ view, id, kb, call, tell = async () => {} }) {
  const load = () => call("view.load", { kb, view, id });
  return {
    kind: "app",
    load,
    onData(cb) {
      const timer = setInterval(() => load().then(cb, () => {}), POLL_MS);
      return () => clearInterval(timer);
    },
    act: (action, args = {}) => call("view.act", { kb, view, id, action, args }),
    tell, // the app keeps it for the conversation the user came from (views/app/session.js)
  };
}
