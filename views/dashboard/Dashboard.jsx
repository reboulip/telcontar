import { useEffect, useRef, useState } from "preact/hooks";
import { problem, translator } from "../shared/i18n.js";
import { Path, Waiting } from "../shared/parts.jsx";
import { useView } from "../shared/useView.js";
import { FIRST, folderRows, inside, lastOf, layout, LINE, LOOSE, MAX_ROWS, ROOT } from "./treemap.js";

const HEIGHT = 340;
const LOW = [43, 50, 61];
const HIGH = [174, 182, 196]; // silver: what telcontar knows for sure

export const colour = (value) =>
  value == null ? "#0e1116" : `rgb(${LOW.map((low, i) => Math.round(low + (HIGH[i] - low) * value)).join(" ")})`;

// The next steps of the server (status.py, _suggestions) are in English only.
// shortcut: known by their words, a new one shows as the server wrote it; give them a code there one day.
const STEPS = [
  [/^resume the interrupted scan/, "step_resume"],
  [/^analyse the (\d+) new/, "step_analyse"],
  [/^reproduce the (\d+) out-of-date/, "step_stale"],
  [/^review the (\d+) duplicates/, "step_duplicates"],
];
export function step(text, t) {
  for (const [known, key] of STEPS) {
    const found = text.match(known);
    if (found) return t(key, { count: Number(found[1]) });
  }
  return text;
}

// `data` is the result of kb.status. `scan` (the app only) starts a scan and resolves when it
// ends, and `analyse` opens the analysis, which shows its own jobs; `pages` (the app only) opens the
// page that does what a command does; `children(reload, status)` (the app only) is what waits for the user in
// this base, and `journeys` (the app only) what a conversation can start from.
const ANALYSIS_JOBS = ["analyze", "runtime_serve"];

export function Dashboard({ transport, scan, analyse, pages, journeys, children }) {
  const { envelope, message, reload } = useView(transport);
  const [note, setNote] = useState("");
  const [scanning, setScanning] = useState(false);
  const [width, setWidth] = useState(960);
  const [size, setSize] = useState("documents"); // what the area of a box follows
  const [chosen, setChosen] = useState(ROOT); // the folder the map and the table show
  const box = useRef(null);
  const here = useRef(null);
  const ready = Boolean(envelope);
  useEffect(() => {
    if (!box.current || !globalThis.ResizeObserver) return undefined;
    const watch = new ResizeObserver(([entry]) => entry.contentRect.width && setWidth(Math.round(entry.contentRect.width)));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, [ready, chosen]);
  if (!envelope) return <Waiting message={message} />;
  const say = translator(envelope.lang);
  const t = (key, values) => say(`dashboard.${key}`, values);
  const status = envelope.data;
  const known = status.reliability.by_folder;
  const within = known.some((b) => b.key.startsWith(`${chosen}/`)) ? chosen : ROOT; // a scan can empty it
  const hasUnits = folderRows(status, "documents", within).some((row) => row.units > 0);
  const rows = folderRows(status, hasUnits ? size : "documents", within);
  const folders = rows.slice(1); // the first row is the folder shown
  const label = (key) => (key === LOOSE ? t("at_root") : lastOf(key));
  const boxes = layout(rows, width, HEIGHT, label);
  const steps = within === ROOT ? [] : within.split("/").map((_, i, parts) => parts.slice(0, i + 1).join("/"));
  const goTo = (key) => {
    if (key === within) return;
    setChosen(key);
    // what was clicked is gone: the keyboard goes on from the name of the folder shown
    requestAnimationFrame(() => here.current?.focus({ preventScroll: true }));
  };
  const shown = (value) => (value == null ? t("not_measured") : say.percent(value));

  const startScan = async () => {
    setScanning(true);
    setNote(t("scanning"));
    try {
      await scan();
      await reload();
      setNote(t("scanned"));
    } catch (error) {
      setNote(error.code === "job_running" ? t("busy") : problem(error));
    }
    setScanning(false);
  };

  return (
    <>
      <div class="heading">
        <div>
          <h1 data-testid="title">{status.kb.name || status.kb.id}</h1>
          <p class="muted">
            <span data-testid="documents">{t("documents", { count: status.documents.live })}</span>
            {status.last_scan ? `, ${t("last_scan", { at: say.when(status.last_scan.at) })}` : `, ${t("never_scanned")}`}
          </p>
        </div>
        {scan && (
          <div class="actions">
            <button type="button" data-testid="scan" disabled={scanning} onClick={startScan}>
              {t("scan")}
            </button>
            {analyse && (
              <button type="button" data-testid="analyse" onClick={analyse}>
                {t("analyse")}
              </button>
            )}
          </div>
        )}
      </div>
      <p role="status" data-testid="result">
        {note || message}
      </p>
      {status.jobs.filter((job) => !analyse || !ANALYSIS_JOBS.includes(job.kind)).map((job) => (
        <p key={job.job_id} class="muted">
          {t("job", { kind: say.code("dashboard.job_", job.kind), done: job.progress?.done ?? 0 })}
        </p>
      ))}
      {children?.(reload, status)}
      {status.suggestions.length > 0 && (
        <>
          <h2>{t("suggestions")}</h2>
          <ul class={pages ? "rows" : "steps"} data-testid="suggestions">
            {status.suggestions.map((s) => (
              <li key={s.text}>
                {pages?.[s.command] ? (
                  <button type="button" class="open" onClick={pages[s.command]}>
                    <span class="what">{step(s.text, t)}</span>
                  </button>
                ) : (
                  <span class="what">{step(s.text, t)}</span>
                )}
                {s.command && !pages && <code>{s.command}</code>}
              </li>
            ))}
          </ul>
        </>
      )}
      {journeys}
      <h2>{t("reliability")}</h2>
      <p class="measure">
        <span data-testid="base-value">{t("base_value", { value: shown(status.reliability.base) })}</span>{" "}
        <span class="muted">{t(status.reliability.base ? "reliability_hint" : "reliability_none")}</span>
      </p>
      {boxes && hasUnits && (
        <fieldset class="sizes" data-testid="sizes">
          <legend>{t("size")}</legend>
          {["documents", "units"].map((each) => (
            <label key={each}>
              <input type="radio" name="size" value={each} checked={size === each} onChange={() => setSize(each)} />{" "}
              {t(`size_${each}`)}
            </label>
          ))}
        </fieldset>
      )}
      {known.some((b) => b.key.includes("/")) && (
        <nav class="crumbs" aria-label={t("shown")} data-testid="crumbs">
          {[ROOT, ...steps].map((key) => {
            const name = key === ROOT ? status.kb.name || status.kb.id : lastOf(key);
            return key === within ? (
              <span key={key} ref={here} tabIndex={-1} aria-current="true">
                {name}
              </span>
            ) : (
              <button key={key} type="button" class="link" onClick={() => goTo(key)}>
                {name}
              </button>
            );
          })}
        </nav>
      )}
      {boxes && (
        // The table below says and does the same: the map is for the eye and the mouse only.
        <div ref={box} aria-hidden="true">
          <svg class="map" viewBox={`0 0 ${width} ${HEIGHT}`} data-testid="map">
            {boxes.map((b) => {
              const [w, h] = [b.x1 - b.x0, b.y1 - b.y0];
              const target = inside(status, b.key);
              return (
                <svg
                  key={b.key}
                  x={b.x0}
                  y={b.y0}
                  width={w}
                  height={h}
                  class={target === within ? undefined : "goes"}
                  onClick={() => b.key !== within && goTo(target)}
                >
                  <rect
                    width={w}
                    height={h}
                    rx="2"
                    fill={colour(b.value)}
                    stroke={b.value == null ? "#545d6b" : "#0e1116"}
                    stroke-dasharray={b.value == null ? "3 3" : undefined}
                  >
                    <title>{`${b.key === LOOSE ? label(b.key) : b.key}, ${t(hasUnits ? size : "documents", { count: hasUnits ? b[size] : b.documents })}, ${shown(b.value)}`}</title>
                  </rect>
                  <text fill={b.value > 0.5 ? "#000" : "#fff"} pointer-events="none">
                    {b.lines.map((line, i) => (
                      <tspan key={i} x="6" y={FIRST + i * LINE}>
                        {line}
                      </tspan>
                    ))}
                  </text>
                </svg>
              );
            })}
          </svg>
          <p class="legend">
            <span>
              {t("less")} <i /> {t("more")}
            </span>
            <span>
              <i class="none" /> {t("not_measured")}
            </span>
            {!hasUnits && <span>{t("area")}</span>}
          </p>
        </div>
      )}
      {rows.length > MAX_ROWS && <p class="warn">{t("too_many", { count: MAX_ROWS })}</p>}
      {folders.length > 0 && (
        <details class="fold" open={!boxes || known.length <= 6}>
          <summary>{t("all_folders", { count: folders.length })}</summary>
          <table data-testid="folders">
            <thead>
              <tr>
                <th>{t("folder")}</th>
                <th class="number">{t("count")}</th>
                {hasUnits && <th class="number">{t("size_units")}</th>}
                <th class="number">{t("value")}</th>
              </tr>
            </thead>
            <tbody>
              {folders.slice(0, MAX_ROWS).map((row) => {
                const path = row.key === LOOSE ? t("at_root") : <Path path={within === ROOT ? row.key : row.key.slice(within.length + 1)} />;
                const opens = inside(status, row.key) === row.key;
                return (
                  <tr key={row.key} class={opens ? "goes" : undefined} onClick={opens ? () => goTo(row.key) : undefined}>
                    <td>
                      {opens ? <button type="button" class="link">{path}</button> : path}
                    </td>
                    <td class="number">{row.documents}</td>
                    {hasUnits && <td class="number">{row.units}</td>}
                    <td class="number">{shown(row.value)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </details>
      )}
    </>
  );
}
