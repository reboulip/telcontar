// The app's session: the boot code of the URL `tct app` opened (60 s, used once) is traded for a
// token kept in sessionStorage, so a reload keeps the session and the code leaves the address bar.
// An open page renews its session, also after a restart of the daemon.
import { appTransport } from "../shared/adapter.js";
import { talkOf } from "./talk.js";

const KEY = "tct.app.token";
const RENEW = "tct.app.renew"; // the token that renews the session, and waits for the next launch
const WINDOW = "tct.app.window"; // set only in the window `tct app` opens

function fail(body, status) {
  const error = new Error(body?.message || `HTTP ${status}`);
  error.code = body?.code || "app_error";
  error.data = body?.data;
  return error;
}

export async function openSession({ location, history, fetch, storage }) {
  const asked = new URLSearchParams(location.search);
  const code = asked.get("t");
  if (history) history.replaceState(null, "", location.pathname + location.hash);
  let token = storage.getItem(KEY);
  async function start(headers, asks) {
    const response = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify(asks),
    });
    const body = await response.json();
    if (!response.ok) throw fail(body, response.status);
    token = body.token;
    storage.setItem(KEY, token);
    storage.setItem(RENEW, body.window);
  }
  // The token that renews outlives the daemon: it goes only to a program that proves it knows it already,
  // not to one that took the port of a daemon that stopped.
  async function checked() {
    const held = storage.getItem(RENEW) || "";
    const [payload, signature] = held.split(".");
    if (!signature) throw fail({ code: "bad_token", message: "No session." }, 403);
    const nonce = crypto.randomUUID();
    const response = await fetch("/api/prove", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload, nonce }),
    });
    const { proof = "" } = await response.json();
    const bytes = (text) => new TextEncoder().encode(text);
    const key = await crypto.subtle.importKey("raw", bytes(signature), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const wanted = new Uint8Array(await crypto.subtle.sign("HMAC", key, bytes(nonce)));
    if (proof !== Array.from(wanted, (byte) => byte.toString(16).padStart(2, "0")).join(""))
      throw fail({ code: "bad_token", message: "Not the daemon that opened this session." }, 403);
    return held;
  }
  const renew = async () => start({ "X-Tct-Token": await checked() }, {});
  if (code) {
    try {
      await start({}, { code });
      if (asked.get("w")) storage.setItem(WINDOW, "1");
    } catch (failure) {
      if (!token) throw failure; // a used or old link, and no session in this tab
    }
  }
  if (!token) throw fail({ code: "bad_token", message: "No session." }, 403);

  const send = (method, params) =>
    fetch(`/api/call/${method}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Tct-Token": token },
      body: JSON.stringify({ params }),
    });

  async function call(method, params = {}) {
    let response = await send(method, params);
    let body = await response.json();
    if (body?.code === "bad_token" && !response.ok) {
      // the daemon restarted: it ran nothing, so the call goes again with a new session
      const renewed = await renew().then(() => true, () => false);
      if (renewed) {
        response = await send(method, params);
        body = await response.json();
      }
    }
    // The system refused a write in this base: the call failed, or the job it asks about did.
    const refused = response.ok ? body?.error?.data : body?.data;
    if (refused?.can_allow) session.onRefused?.(refused.path);
    if ((response.ok ? body?.error?.code : body?.code) === "internal") session.onInternal?.();
    if (!response.ok) throw fail(body, response.status);
    return body;
  }

  // The window waits here for the address of the next `tct app` or right-click.
  async function nextAddress() {
    const response = await fetch("/api/window", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Tct-Token": await checked() },
    });
    const body = await response.json();
    if (!response.ok) throw fail(body, response.status);
    return body.url;
  }

  // One transport per view object, so a screen that renders again keeps its own.
  const transports = new Map();
  const session = { call, view, renew, nextAddress: storage.getItem(WINDOW) ? nextAddress : null, onRefused: null, onInternal: null };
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
