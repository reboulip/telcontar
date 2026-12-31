import { useEffect, useRef, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Markdown } from "../shared/Markdown.jsx";
import { Emblem } from "../shared/parts.jsx";
import { SchemaForm, initial } from "../shared/SchemaForm.jsx";
import { drawGraph } from "../subgraph/draw.js";
import { Subgraph } from "../subgraph/Subgraph.jsx";
import { JOURNEYS, JourneyRows } from "./journeys.jsx";
import { talkOf } from "./talk.js";

const ENDED = new Set(["succeeded", "failed", "cancelled", "interrupted"]);
const MAC = /mac/i.test(globalThis.navigator?.platform || "");
const RECENT = 3; // past conversations shown at once: the journeys stay in sight
export const TIMING = { poll: 400 }; // tests set it lower

// Where a view a turn opened lives in the app; the subgraph has no screen and opens here.
export function routeOfView(view, id) {
  if (view === "plan") return { screen: "plans", obj: id };
  if (view === "policy") return { screen: "plans", obj: `policy-${id}` };
  if (["review", "capitalisation", "bundle", "bundles", "sheet"].includes(view)) return { screen: "reviews", obj: `${view}-${id}` };
  if (view === "profile") return { screen: "settings", obj: "profile" };
  if (view === "taxonomy" || view === "dashboard") return { screen: view, obj: "" };
  return null;
}

// The view a link of the daemon's own page names (its token is not needed here, nor its port: a
// link of a past conversation still opens).
export function viewOfLink(address) {
  // A cited document: a browser opens no file from a web page, so its record shows, with the passages.
  if (address.startsWith("file://")) {
    const seed = btoa(JSON.stringify([address.replace(/[^\x00-\x7f]+/g, encodeURIComponent)])); // subgraph.py
    return { view: "subgraph", id: seed.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "") };
  }
  const [, view, id] = address.match(/^http:\/\/127\.0\.0\.1:\d+\/ui\/([a-z]+)\/([^/?#]+)/) || [];
  return view && (view === "subgraph" || routeOfView(view, id)) ? { view, id: decodeURIComponent(id) } : null;
}

// The dialogue screen (AL12): turns with the embedded runtime over runtime.chat, its events read
// with runtime.chat_events while a turn runs, a journey to start from, the views a turn opens, and
// the questions of the server, which only the user answers here.
// The daemon keeps the conversations: the address of one (#/<kb>/dialogue/<id>) opens it again, its
// running turn included; without an id, the screen starts a new one and lists the past ones.
// A route's object can also name the journey to start from (#/<kb>/dialogue/discover: the
// right-click menu).
export const chatOf = (obj) => (JOURNEYS.includes(obj) ? "" : obj || "");

// Another conversation is another component: what the one left behind still receives goes nowhere.
export function Dialogue(props) {
  const obj = props.route?.obj || "";
  const seen = useRef({ obj, id: chatOf(obj), key: 0 }).current;
  if (seen.obj !== obj) {
    seen.obj = obj;
    if (seen.id !== chatOf(obj)) Object.assign(seen, { id: chatOf(obj), key: seen.key + 1 });
  }
  // A new conversation gets its address with its first turn, and goes on where it is.
  const started = (id) => {
    if (seen.id === id) return;
    seen.id = id;
    props.navigate({ screen: "dialogue", obj: id });
  };
  return <Conversation key={seen.key} {...props} id={seen.id} started={started} />;
}

function Conversation({ session, kb, navigate, t, route, id, started }) {
  const talk = talkOf(session, kb);
  const chat = useRef(id); // the chat goes on with its id
  const cursor = useRef(0); // the events already read
  const [past, setPast] = useState([]);
  const [turns, setTurns] = useState([]);
  const mine = id && talk.draft?.chat === id; // what a decision in another screen left to say is for one conversation
  const [text, setText] = useState(mine ? talk.draft.text : "");
  const [journey, setJourney] = useState(JOURNEYS.includes(route?.obj) ? route.obj : "");
  const [ask, setAsk] = useState(null);
  const [answer, setAnswer] = useState(null);
  const [graph, setGraph] = useState(null);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState(null); // the turn that runs: its id, and the wait of a rate limit
  const [note, setNote] = useState("");
  const box = useRef(null); // where the user writes
  const live = useRef(true);
  useEffect(() => () => (live.current = false), []);
  useEffect(() => {
    if (mine) talk.draft = null;
    if (id) reopen();
    else list();
  }, []);
  // A new journey in the address of a screen that is already open (a second right-click).
  useEffect(() => {
    if (JOURNEYS.includes(route?.obj)) setJourney(route.obj);
  }, [route?.obj]);

  const update = (change) =>
    setTurns((before) => [...before.slice(0, -1), { ...before.at(-1), ...change(before.at(-1)) }]);
  const apply = (events, jobId) => {
    for (const event of events) {
      if (event.job_id !== jobId) continue;
      if (event.type === "runtime.chat.text") update((m) => ({ text: m.text + event.delta }));
      else if (event.type === "runtime.chat.tool") update((m) => ({ tools: [...m.tools, event.tool] }));
      else if (event.type === "runtime.chat.view") {
        const { view, id, draft } = event; // a profile: the last draft counts
        update((m) => ({ views: [...m.views.filter((v) => !draft || !v.draft), { view, id, ...(draft ? { draft } : {}) }] }));
      }
      else if (event.type === "runtime.chat.ask") {
        setAsk(event);
        setAnswer(initial(event.schema, event.schema) || {});
      }
    }
  };

  const list = () =>
    session.call("runtime.chats", { kb }).then(
      (found) => setPast(found.chats),
      (error) => setNote(problem(error)),
    );

  // Follow a turn that runs until it ends.
  const follow = async (jobId) => {
    for (;;) {
      const job = await session.call("job.status", { job_id: jobId });
      const page = await session.call("runtime.chat_events", { chat_id: chat.current, since: cursor.current });
      if (!live.current) return;
      cursor.current = page.next;
      setJob({ id: jobId, waiting: job.waiting });
      apply(page.events, jobId);
      if (ENDED.has(job.state)) {
        setAsk(null);
        setJob(null);
        if (job.state === "succeeded") update(() => ({ text: job.result.text, report: job.result }));
        else update(() => ({ failed: job.error ? problem(job.error) : t("dialogue.stopped") }));
        break;
      }
      await new Promise((done) => setTimeout(done, TIMING.poll));
    }
  };

  const reopen = async () => {
    setBusy(true);
    setNote("");
    try {
      const found = await session.call("runtime.chat_get", { kb, chat_id: id });
      if (!live.current) return;
      const shown = found.turns.flatMap((turn) => [
        { who: "user", text: turn.user },
        {
          who: "model",
          text: turn.text,
          tools: turn.tools,
          views: turn.views,
          ...(turn.stopped === "failed" ? { failed: t("dialogue.stopped") } : { report: { ...turn, price_usd: null } }),
        },
      ]);
      const now = found.running;
      if (now) shown.push({ who: "user", text: now.text }, { who: "model", text: "", tools: [], views: [] });
      talk.chat = id;
      setTurns(shown);
      if (now) await follow(now.job_id);
    } catch (error) {
      setNote(problem(error));
    }
    setBusy(false);
  };

  const send = async () => {
    const said = text.trim();
    if (!said && (!journey || journey === "ask")) {
      setNote(t(journey ? "dialogue.need_question" : "dialogue.need_text"));
      return box.current?.focus();
    }
    setBusy(true);
    setNote("");
    try {
      const wire = { kb, ...(said ? { text: said } : {}), ...(chat.current ? { chat_id: chat.current } : {}), ...(journey ? { prompt: journey } : {}) };
      const sent = await session.call("runtime.chat", wire);
      if (!live.current) return; // the user left: the list has it
      talk.chat = chat.current = sent.chat_id;
      started(sent.chat_id);
      setText("");
      setJourney("");
      setTurns((before) => [...before, { who: "user", text: sent.said }, { who: "model", text: "", tools: [], views: [] }]);
      await follow(sent.job_id);
    } catch (error) {
      setNote(error.code === "job_running" ? t("dialogue.busy") : problem(error));
    }
    setBusy(false);
  };

  const reply = async (action) => {
    const sent = { request_id: ask.request_id, action, ...(action === "accept" ? { content: answer } : {}) };
    try {
      await session.call("runtime.answer", sent);
      setAsk(null);
    } catch (error) {
      setNote(problem(error));
      setAsk(null); // answered elsewhere, or its turn ended
    }
  };

  const openView = (shown) => {
    const where = routeOfView(shown.view, shown.id);
    if (shown.draft) talk.profile = shown.draft; // the editor of the profile takes it
    return where ? navigate(where) : setGraph(shown);
  };
  const followLink = (address) => {
    const shown = viewOfLink(address);
    return shown && (() => openView(shown));
  };
  const words = { add: t("profile.add"), remove: t("profile.remove"), none: t("profile.none") };
  // What was just said, or asked, is at the end of the page.
  useEffect(() => {
    if (turns.length) document.scrollingElement?.scrollTo?.({ top: document.scrollingElement.scrollHeight });
  }, [turns.length, ask]);
  const start = (id) => {
    setJourney(id === journey ? "" : id);
    box.current?.focus();
  };
  const pastRow = (row) => (
    <li key={row.chat_id}>
      <button type="button" class="open" disabled={busy} onClick={() => navigate({ screen: "dialogue", obj: row.chat_id })}>
        <span class="what">
          <bdi>{row.title}</bdi>
          <span class="muted">{row.running ? t("dialogue.running") : t.when(row.updated_at)}</span>
        </span>
      </button>
    </li>
  );
  const talking = Boolean(id || turns.length);
  const leave = () => navigate({ screen: "dialogue", obj: "" });
  return (
    <section class="dialogue">
      {talking && (
        <button type="button" class="back" data-testid="to-chats" onClick={leave}>
          {t("dialogue.all")}
        </button>
      )}
      <h1 class={talking ? "unseen" : ""}>{t("dialogue.title")}</h1>
      {!talking && (
        <>
          <p class="lead">{t("dialogue.about")}</p>
          {past.length > 0 && (
            <div data-testid="past">
              <h2>{t("dialogue.past")}</h2>
              <ul class="rows">{past.slice(0, RECENT).map(pastRow)}</ul>
              {past.length > RECENT && (
                <details>
                  <summary>{t("dialogue.older", { count: past.length - RECENT })}</summary>
                  <ul class="rows">{past.slice(RECENT).map(pastRow)}</ul>
                </details>
              )}
              <h2>{t("dialogue.fresh")}</h2>
            </div>
          )}
          <JourneyRows t={t} chosen={journey} disabled={busy} about onPick={start}>
            <li>
              <button type="button" class="open" data-testid="analyse" onClick={() => navigate({ screen: "dashboard", obj: "analyse" })}>
                <span class="what">
                  <strong>{t("dialogue.journey_analyse")}</strong>
                  <span class="muted">{t("dialogue.about_analyse")}</span>
                </span>
              </button>
            </li>
          </JourneyRows>
        </>
      )}
      <ol class="turns" data-testid="turns" aria-live="polite" aria-busy={busy}>
        {turns.map((turn, index) =>
          turn.who === "user" ? (
            <li key={index} class="user" data-testid="turn-user">
              <p dir="auto">{turn.text}</p>
            </li>
          ) : (
            <li key={index} class="model" data-testid="turn-model">
              <div class="speaker">
                <Emblem size={24} />
                telcontar
              </div>
              <Markdown text={turn.text} follow={followLink} />
              {turn.views?.length > 0 && (
                <div class="actions">
                  {turn.views.map((shown, at) => (
                    <button
                      type="button"
                      key={at}
                      class={routeOfView(shown.view, shown.id) ? "main" : ""}
                      data-testid={`open-${shown.view}`}
                      onClick={() => openView(shown)}
                    >
                      {t(`dialogue.open_${shown.view}`)}
                    </button>
                  ))}
                </div>
              )}
              {turn.report?.stopped === "limit" && <p class="warn">{t("dialogue.limit")}</p>}
              {turn.failed && <p class="error">{turn.failed}</p>}
              {(turn.tools?.length > 0 || turn.report) && (
                <details>
                  <summary>{t("dialogue.details")}</summary>
                  {turn.tools?.length > 0 && (
                    <div data-testid="tools">{t("dialogue.tools", { tools: [...new Set(turn.tools)].join(", ") })}</div>
                  )}
                  {turn.report && (
                    <div data-testid="usage">
                      {t("dialogue.usage", { tokens: turn.report.total_tokens })}
                      {turn.report.price_usd !== null && ` ${t("dialogue.price", { usd: turn.report.price_usd })}`}
                    </div>
                  )}
                </details>
              )}
            </li>
          ),
        )}
      </ol>
      {busy && !ask && (
        <p class="working" data-testid="working">
          {job?.waiting ? t("common.limited", { seconds: job.waiting }) : t("dialogue.working")}{" "}
          {job && (
            <button type="button" data-testid="stop" onClick={() => session.call("job.cancel", { job_id: job.id }).catch((error) => setNote(problem(error)))}>
              {t("analysis.stop")}
            </button>
          )}
        </p>
      )}
      {ask && (
        <section class="ask" data-testid="ask" role="dialog" aria-label={t("dialogue.asks")}>
          <h2>{t("dialogue.asks")}</h2>
          <p style={{ whiteSpace: "pre-wrap" }}>{ask.message}</p>
          <SchemaForm schema={ask.schema} value={answer} onChange={setAnswer} words={words} />
          <div class="actions">
            <button type="button" class="yes" data-testid="accept" onClick={() => reply("accept")}>
              {t("dialogue.accept")}
            </button>
            <button type="button" class="no" data-testid="decline" onClick={() => reply("decline")}>
              {t("dialogue.decline")}
            </button>
            <button type="button" class="plain" onClick={() => reply("cancel")}>
              {t("dialogue.cancel")}
            </button>
          </div>
        </section>
      )}
      {graph && (
        <section data-testid="graph">
          <button type="button" class="back" onClick={() => setGraph(null)}>
            {t("dialogue.close_graph")}
          </button>
          <Subgraph key={graph.id} transport={session.view("subgraph", graph.id, kb)} draw={drawGraph} />
        </section>
      )}
      <form
        class="composer"
        data-testid="say"
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
      >
        <p role="status" data-testid="result" class={ask ? "unseen" : ""}>
          {ask ? t("dialogue.asked", { message: ask.message }) : note}
        </p>
        <fieldset disabled={busy} hidden={Boolean(ask)}>
          <textarea
            ref={box}
            data-testid="text"
            rows={2}
            aria-label={t("dialogue.text")}
            placeholder={t(journey ? `dialogue.say_${journey === "ask" ? "ask" : "journey"}` : "dialogue.text")}
            value={text}
            aria-keyshortcuts="Control+Enter Meta+Enter"
            onInput={(event) => setText(event.currentTarget.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey) || event.isComposing) return;
              event.preventDefault();
              if (!event.repeat) send();
            }}
          />
          <div class="actions">
            <label class="journey" hidden={!talking}>
              {t("dialogue.journey")}
              <select data-testid="journey" value={journey} onChange={(event) => setJourney(event.currentTarget.value)}>
                <option value="">{t("dialogue.free")}</option>
                {JOURNEYS.map((id) => (
                  <option key={id} value={id}>
                    {t(`dialogue.journey_${id}`)}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              data-testid="new-chat"
              hidden={!talking}
              onClick={leave}
            >
              {t("dialogue.new")}
            </button>
            <button type="submit" class="main" data-testid="send">
              {t("dialogue.send")}
            </button>
            <span class="muted keys">{t("dialogue.keys", { key: MAC ? "⌘" : t("dialogue.ctrl") })}</span>
          </div>
        </fieldset>
      </form>
    </section>
  );
}
