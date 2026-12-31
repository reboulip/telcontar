import { useEffect, useRef, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { followJob } from "./jobs.js";
import { talkOf } from "./talk.js";

const DEPTHS = ["L2", "L3"];
const LEFT_OUT = ["blocked", "failed", "skipped", "duplicate", "current"];
const BY_HAND = ["failed", "skipped"]; // a model can do nothing more for these: the user can
export const TIMING = { pause: 500 }; // tests set it lower

// The analysis of the documents by the model of the user, in the dashboard: choose the depth, see
// the estimate, agree, follow, read the report. Nothing is sent before the user agrees. The jobs run
// in the daemon: another screen and back, or a reload while one runs, finds them again.
export function Analysis({ session, kb, lang, asked, navigate, reload, t }) {
  const talk = talkOf(session, kb);
  const [shown, setShown] = useState(undefined); // {phase, ...}; undefined until the jobs were read
  const [depth, setDepth] = useState(talk.analysis?.depth || "L2");
  const [ready, setReady] = useState(null); // is there a model to use? null while it is read
  const [progress, setProgress] = useState(null);
  const [note, setNote] = useState("");
  const live = useRef(true);
  const box = useRef(null);
  const moved = useRef(false); // the user acted here: the focus follows the panel
  const sent = useRef(false); // a request is on its way: a second click must not hide the run of the first
  const phase = shown?.phase ?? (shown === null && asked ? "choose" : null);
  const number = (value) => Number(value).toLocaleString(lang, { maximumFractionDigits: 4 });

  const follow = (job_id) => {
    setProgress(null);
    return followJob(session.call, job_id, { pause: TIMING.pause, onProgress: setProgress, live: () => live.current });
  };
  // An analysis this page did not start may serve another purpose: its progress only.
  const preparing = async (job_id, ours = true) => {
    setShown({ phase: "preparing", job_id });
    const result = await follow(job_id);
    if (result) setShown(ours ? { phase: "agree", result } : null);
  };
  const running = async (job_id) => {
    setShown({ phase: "running", job_id });
    const result = await follow(job_id);
    if (!result) return;
    setShown({ phase: "report", result });
    reload();
  };
  const act = async (work, back = null) => {
    setNote("");
    try {
      await work();
    } catch (error) {
      if (!live.current) return;
      if (!back) talk.analysis = null;
      setShown(back);
      if (error.code === "cancelled") setNote(t("analysis.stopped"));
      else setNote(error.code === "job_running" ? t("dashboard.busy") : problem(error));
    }
  };

  useEffect(() => {
    act(async () => {
      const kept = talk.analysis;
      if (kept?.serve) return running(kept.serve);
      if (kept?.prepare) return preparing(kept.prepare);
      const jobs = (await session.call("kb.status", { kb })).jobs.filter((j) => ["queued", "running"].includes(j.state));
      if (!live.current) return;
      const serve = jobs.find((job) => job.kind === "runtime_serve");
      const prepare = jobs.find((job) => job.kind === "analyze");
      if (serve) return running(serve.job_id);
      if (prepare) return preparing(prepare.job_id, false);
      setShown(null);
    });
    return () => (live.current = false);
  }, []);
  useEffect(() => {
    if (asked || moved.current) box.current?.focus();
  }, [phase, shown?.stopping]); // the button the user pressed goes: the panel takes the focus
  useEffect(() => {
    if (phase !== "choose") return;
    session.call("runtime.providers", {}).then(
      (found) => live.current && setReady(found.providers.some((row) => row.active && row.has_key)),
      (error) => live.current && setNote(problem(error)),
    );
  }, [phase]);

  const ask = async (method, params) => {
    sent.current = true;
    try {
      return (await session.call(method, params)).job_id;
    } finally {
      sent.current = false;
    }
  };
  const prepare = () => {
    if (sent.current) return undefined;
    return act(async () => {
      const job_id = await ask("kb.analyze", { kb, depth, embedded: true });
      talk.analysis = { prepare: job_id, depth };
      await preparing(job_id);
    });
  };
  const start = () => {
    if (sent.current) return undefined;
    return act(async () => {
      const { worklist_id, estimate } = shown.result;
      const wire = { kb, worklist_id, budget_tokens: Math.max(1, estimate.runtime_tokens) };
      const job_id = await ask("runtime.serve", wire);
      talk.analysis = { serve: job_id, depth };
      await running(job_id);
    }, shown);
  };
  const stop = () => {
    const { job_id } = shown;
    const stopping = (value) => setShown((now) => (now?.job_id === job_id ? { ...now, stopping: value } : now));
    stopping(true);
    setNote("");
    session.call("job.cancel", { job_id }).catch((error) => {
      setNote(problem(error));
      stopping(false); // the user can try again
    });
  };
  const close = () => {
    talk.analysis = null;
    setNote("");
    setShown(null);
    navigate({ screen: "dashboard" });
  };
  const button = (name, onClick, kind = "") => (
    <button
      type="button"
      class={kind}
      data-testid={`analysis-${name}`}
      onClick={() => {
        moved.current = true;
        return onClick();
      }}
    >
      {t(`analysis.${name}`)}
    </button>
  );
  const status = (
    <p role="status" data-testid="analysis-note">
      {note}
    </p>
  );
  if (!phase) return status;

  const result = shown?.result;
  let body;
  if (phase === "choose") {
    body = (
      <>
        <p>{t("analysis.about")}</p>
        {ready === false ? (
          <>
            <p>{t("analysis.no_model")}</p>
            <div class="actions">
              {button("settings", () => navigate({ screen: "settings" }), "main")}
              {button("close", close)}
            </div>
          </>
        ) : (
          <>
            <fieldset>
              <legend class="unseen">{t("analysis.depth")}</legend>
              {DEPTHS.map((id) => (
                <label class="choice" key={id}>
                  <input type="radio" name="depth" data-testid={`depth-${id}`} checked={depth === id} onChange={() => setDepth(id)} />
                  <span>
                    <strong>{t(`analysis.${id}`)}</strong> <span class="muted">{t(`analysis.${id}_about`)}</span>
                  </span>
                </label>
              ))}
            </fieldset>
            <div class="actions">
              {button("prepare", prepare, "main")}
              {button("close", close)}
            </div>
          </>
        )}
      </>
    );
  } else if (phase === "preparing" || phase === "running") {
    const { done = 0, total, waiting } = progress || {};
    body = (
      <>
        <p id="analysis-doing">{t(`analysis.${phase}`)}</p>
        <progress aria-labelledby="analysis-doing" value={total ? done : undefined} max={total || undefined} />
        <p class="muted" data-testid="analysis-progress">
          {total ? t("analysis.progress", { done, total }) : ""}
          {waiting > 0 && ` ${t("common.limited", { seconds: waiting })}`}
        </p>
        <div class="actions">
          {shown.stopping ? <p class="working">{t("analysis.stopping")}</p> : button("stop", stop)}
        </div>
      </>
    );
  } else if (phase === "agree") {
    const { runtime_tokens: tokens, runtime_price_usd: usd } = result.estimate;
    const left = LEFT_OUT.filter((why) => result.counts[why]);
    body = (
      <>
        <p>{result.items ? t("analysis.will_read", { count: result.items }) : t("analysis.nothing")}</p>
        {result.items > 0 && (
          <p data-testid="analysis-cost">
            {t("analysis.cost", { tokens: number(tokens) })}{" "}
            {usd === null ? t("analysis.no_price") : t("analysis.price", { usd: number(usd) })} {t("analysis.at_most")}
          </p>
        )}
        {left.length > 0 && (
          <ul class="muted" data-testid="analysis-left">
            {left.map((why) => (
              <li key={why}>
                {BY_HAND.includes(why) ? (
                  <button type="button" class="plain" onClick={() => navigate({ screen: "reviews", obj: "hand" })}>
                    {t(`analysis.left_${why}`, { count: result.counts[why] })}
                  </button>
                ) : (
                  t(`analysis.left_${why}`, { count: result.counts[why] })
                )}
              </li>
            ))}
          </ul>
        )}
        <div class="actions">
          {result.items > 0 && button("start", start, "yes")}
          {button(result.items ? "not_now" : "close", close)}
        </div>
      </>
    );
  } else {
    const again = result.stopped !== "done";
    body = (
      <>
        <p>{t(`analysis.end_${result.stopped}`)}</p>
        <ul data-testid="analysis-report">
          <li>{t("analysis.read", { count: result.items - result.failed })}</li>
          {result.failed > 0 && <li>{t("analysis.unfinished", { count: result.failed })}</li>}
          {result.remaining > 0 && <li>{t("analysis.remaining", { count: result.remaining })}</li>}
          <li>
            {t("analysis.spent", { tokens: number(result.total_tokens) })}{" "}
            {result.price_usd !== null && t("analysis.price", { usd: number(result.price_usd) })}
          </li>
        </ul>
        <div class="actions">
          {again && button("go_on", talk.analysis ? prepare : () => setShown({ phase: "choose" }), "main")}
          {button("close", close)}
        </div>
      </>
    );
  }
  return (
    <section class="panel analysis" data-testid="analysis" aria-labelledby="analysis-title" tabIndex={-1} ref={box}>
      <h2 id="analysis-title">{t("analysis.title")}</h2>
      {body}
      {status}
    </section>
  );
}
