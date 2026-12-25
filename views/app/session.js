// The app's session: the boot code of the URL `tct app` opened (60 s, used once) is traded for a
// token kept in sessionStorage, so a reload keeps the session and the code leaves the address bar.
import { appTransport } from "../shared/adapter.js";
import { talkOf } from "./talk.js";

const KEY = "tct.app.token";

function fail(body, status) {
  const error = new Error(body?.message || `HTTP ${status}`);
  error.code = body?.code || "app_error";
  error.data = body?.data;
  return error;
}

export async function openSession({ location, history, fetch, storage }) {
  const code = new URLSearchParams(location.search).get("t");
  if (history) history.replaceState(null, "", location.pathname + location.hash);
  let token = storage.getItem(KEY);
  if (code) {
    const response = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    });
    const body = await response.json();
    if (response.ok) {
      token = body.token;
      storage.setItem(KEY, token);
    } else if (!token) {
      throw fail(body, response.status); // a used or old link, and no session in this tab
    }
  }
  if (!token) throw fail({ code: "bad_token", message: "No session." }, 403);

  async function call(method, params = {}) {
    const response = await fetch(`/api/call/${method}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Tct-Token": token },
      body: JSON.stringify({ params }),
    });
    const body = await response.json();
    // The system refused a write in this base: the call failed, or the job it asks about did.
    const refused = response.ok ? body?.error?.data : body?.data;
    if (refused?.can_allow) session.onRefused?.(refused.path);
    if (!response.ok) throw fail(body, response.status);
    return body;
  }

  // One transport per view object, so a screen that renders again keeps its own.
  const transports = new Map();
  const session = { call, view, onRefused: null };
  function view(name, id, kb) {
    const key = `${kb}/${name}/${id}`;
    // What a decision tells the conversation waits there, written but not sent: a turn is paid.
    const tell = async (text) => {
      const talk = talkOf(session, kb);
      if (talk.chat) talk.draft = { chat: talk.chat, text };
    };
    if (!transports.has(key)) transports.set(key, appTransport({ view: name, id, kb, call, tell }));
    return transports.get(key);
  }
  return session;
}
