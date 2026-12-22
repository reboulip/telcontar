import { useEffect, useRef, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Markdown } from "../shared/Markdown.jsx";
import { Emblem } from "../shared/parts.jsx";
import { SchemaForm, initial } from "../shared/SchemaForm.jsx";
import { drawGraph } from "../subgraph/draw.js";
import { Subgraph } from "../subgraph/Subgraph.jsx";

const JOURNEYS = ["ask", "check", "discover", "taxonomy", "ventilate", "bundles", "capitalise"];
const ENDED = new Set(["succeeded", "failed", "cancelled", "interrupted"]);
export const TIMING = { poll: 400 }; // tests set it lower

// Where a view a turn opened lives in the app; the subgraph has no screen and opens here.
export function routeOfView(view, id) {
  if (view === "plan") return { screen: "plans", obj: id };
  if (view === "policy") return { screen: "plans", obj: `policy-${id}` };
  if (["review", "capitalisation", "bundle", "bundles"].includes(view)) return { screen: "reviews", obj: `${view}-${id}` };
  if (view === "taxonomy" || view === "dashboard") return { screen: view, obj: "" };
  return null;
}

// The dialogue screen (AL12): turns with the embedded runtime over runtime.chat, its events read
// with runtime.chat_events while a turn runs, a journey to start from, the views a turn opens, and
// the questions of the server, which only the user answers here.
// shortcut: the shown turns live in this screen only; leaving it drops them (the daemon keeps the
// chat's history for the model). Keep them in the app's state if users switch screens mid-chat.
// A route's object names the journey to start from (#/<kb>/dialogue/discover: the right-click menu).
export function Dialogue({ session, kb, navigate, t, route }) {
  const [chat, setChat] = useState(null); // {id, next}: the chat goes on with its id
  const [turns, setTurns] = useState([]);
  const [text, setText] = useState("");
  const [journey, setJourney] = useState(JOURNEYS.includes(route?.obj) ? route.obj : "");
  const [ask, setAsk] = useState(null);
  const [answer, setAnswer] = useState(null);
  const [graph, setGraph] = useState(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const box = useRef(null); // where the user writes
  const live = useRef(true);
  useEffect(() => () => (live.current = false), []);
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
      else if (event.type === "runtime.chat.view") update((m) => ({ views: [...m.views, { view: event.view, id: event.id }] }));
      else if (event.type === "runtime.chat.ask") {
        setAsk(event);
        setAnswer(initial(event.schema, event.schema) || {});
      }
    }
  };

  const send = async () => {
    const said = text.trim();
    if (!said) return;
    setBusy(true);
    setNote("");
    try {
      const wire = { kb, text: said, ...(chat ? { chat_id: chat.id } : {}), ...(journey ? { prompt: journey } : {}) };
      const started = await session.call("runtime.chat", wire);
      let next = chat?.id === started.chat_id ? chat.next : 0;
      setText("");
      setJourney("");
      setTurns((before) => [...before, { who: "user", text: said }, { who: "model", text: "", tools: [], views: [] }]);
      for (;;) {
        const job = await session.call("job.status", { job_id: started.job_id });
        const page = await session.call("runtime.chat_events", { chat_id: started.chat_id, since: next });
        next = page.next;
        if (!live.current) return;
        apply(page.events, started.job_id);
        if (ENDED.has(job.state)) {
          setAsk(null);
          if (job.state === "succeeded") update(() => ({ text: job.result.text, report: job.result }));
          else update(() => ({ failed: job.error ? problem(job.error) : t("dialogue.stopped") }));
          break;
        }
        await new Promise((done) => setTimeout(done, TIMING.poll));
      }
      setChat({ id: started.chat_id, next });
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

  const words = { add: t("profile.add"), remove: t("profile.remove"), none: t("profile.none") };
  // What was just said, or asked, is at the end of the page.
  useEffect(() => {
    if (turns.length) document.scrollingElement?.scrollTo?.({ top: document.scrollingElement.scrollHeight });
  }, [turns.length, ask]);
  const start = (id) => {
    setJourney(id === journey ? "" : id);
    box.current?.focus();
  };
  return (
    <section class="dialogue">
      <h1 class={turns.length ? "unseen" : ""}>{t("dialogue.title")}</h1>
      {!turns.length && (
        <>
          <p class="lead">{t("dialogue.about")}</p>
          <ul class="rows journeys">
            {JOURNEYS.map((id) => (
              <li key={id}>
                <button type="button" class="open" aria-pressed={journey === id} disabled={busy} onClick={() => start(id)}>
                  <span class="what">
                    <strong>{t(`dialogue.journey_${id}`)}</strong>
                    <span class="muted">{t(`dialogue.about_${id}`)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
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
              <Markdown text={turn.text} />
              {turn.views?.length > 0 && (
                <div class="actions">
                  {turn.views.map((shown, at) => {
                    const where = routeOfView(shown.view, shown.id);
                    return (
                      <button
                        type="button"
                        key={at}
                        class={where ? "main" : ""}
                        data-testid={`open-${shown.view}`}
                        onClick={() => (where ? navigate(where) : setGraph(shown))}
                      >
                        {t(`dialogue.open_${shown.view}`)}
                      </button>
                    );
                  })}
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
          {t("dialogue.working")}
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
            onInput={(event) => setText(event.currentTarget.value)}
          />
          <div class="actions">
            <label class="journey" hidden={!turns.length}>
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
              hidden={!turns.length}
              onClick={() => {
                setChat(null);
                setTurns([]);
                setGraph(null);
              }}
            >
              {t("dialogue.new")}
            </button>
            <button type="submit" class="main" data-testid="send">
              {t("dialogue.send")}
            </button>
          </div>
        </fieldset>
      </form>
    </section>
  );
}
