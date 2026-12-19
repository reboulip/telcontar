import { useState } from "preact/hooks";
import { loading, translator } from "../shared/i18n.js";
import { useView } from "../shared/useView.js";
import { folderRows, layout, MAX_ROWS } from "./treemap.js";

const WIDTH = 640;
const HEIGHT = 320;

// 0 is red, 1 is green; a folder with nothing to measure is grey.
export const colour = (value) =>
  value == null ? "#9ca3af" : `hsl(${Math.round(value * 120)} 60% 42%)`;

// `data` is the result of kb.status. `scan` (the app only) starts a scan and resolves when it ends.
export function Dashboard({ transport, scan }) {
  const { envelope, message, reload } = useView(transport);
  const [note, setNote] = useState("");
  const [scanning, setScanning] = useState(false);
  if (!envelope) return <p data-testid="result">{message || loading()}</p>;
  const say = translator(envelope.lang);
  const t = (key, values) => say(`dashboard.${key}`, values);
  const status = envelope.data;
  const rows = folderRows(status);
  const folders = rows.slice(1); // the first row is the whole base
  const boxes = layout(rows, WIDTH, HEIGHT);
  const shown = (value) => (value == null ? t("not_measured") : `${Math.round(value * 100)} %`);

  const startScan = async () => {
    setScanning(true);
    setNote(t("scanning"));
    try {
      await scan();
      await reload();
      setNote(t("scanned"));
    } catch (error) {
      setNote(error.code === "job_running" ? t("busy") : `${error.code}: ${error.message}`);
    }
    setScanning(false);
  };

  return (
    <>
      <h1 data-testid="title">
        {t("title", { name: status.kb.name || status.kb.id })}
      </h1>
      <p data-testid="documents">{t("documents", status.documents)}</p>
      <p>{status.last_scan ? t("last_scan", { at: status.last_scan.at }) : t("never_scanned")}</p>
      {status.jobs.map((job) => (
        <p key={job.job_id} class="muted">
          {t("job", { kind: job.kind, done: job.progress?.done ?? 0 })}
        </p>
      ))}
      {scan && (
        <div class="actions">
          <button type="button" data-testid="scan" disabled={scanning} onClick={startScan}>
            {t("scan")}
          </button>
        </div>
      )}
      <h2>{t("reliability")}</h2>
      <p data-testid="base-value">{t("base_value", { value: shown(status.reliability.base) })}</p>
      {boxes && (
        // The table below says the same: the map is for the eye only.
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} width="100%" aria-hidden="true" data-testid="map">
          {boxes.map((box) => (
            <g key={box.key}>
              <rect
                x={box.x0}
                y={box.y0}
                width={box.x1 - box.x0}
                height={box.y1 - box.y0}
                fill={colour(box.value)}
                stroke="#fff"
              >
                <title>{`${box.key}: ${shown(box.value)}`}</title>
              </rect>
              {box.x1 - box.x0 > 60 && (
                <text x={box.x0 + 3} y={box.y0 + 11} font-size="10" fill="#fff">
                  {box.key.split("/").at(-1)}
                </text>
              )}
            </g>
          ))}
        </svg>
      )}
      {rows.length > MAX_ROWS && <p class="warn">{t("too_many", { count: MAX_ROWS })}</p>}
      {folders.length > 0 && (
        <table data-testid="folders">
          <thead>
            <tr>
              <th class="wide">{t("folder")}</th>
              <th>{t("count")}</th>
              <th>{t("value")}</th>
            </tr>
          </thead>
          <tbody>
            {folders.slice(0, MAX_ROWS).map((row) => (
              <tr key={row.key}>
                <td class="wide">
                  <bdi>{row.key}</bdi>
                </td>
                <td>{row.documents}</td>
                <td>{shown(row.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {status.suggestions.length > 0 && (
        <>
          <h2>{t("suggestions")}</h2>
          <ul data-testid="suggestions">
            {status.suggestions.map((s) => (
              <li key={s.text}>
                {s.text}
                {s.command && (
                  <>
                    {" "}
                    <code>{s.command}</code>
                  </>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      <p role="status" data-testid="result">
        {note || message}
      </p>
    </>
  );
}
