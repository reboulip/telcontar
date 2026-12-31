import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { problem } from "../shared/i18n.js";
import { Waiting } from "../shared/parts.jsx";
import { drawGraph } from "../subgraph/draw.js";
import { Subgraph } from "../subgraph/Subgraph.jsx";

const FIRST = 50;
const fold = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
// As seed_of (subgraph.py): base64url of a JSON list, its characters in ASCII.
const seedOf = (id) =>
  btoa(JSON.stringify([id]).replace(/[^\x00-\x7f]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

// Proof of concept (BL56): search a name, open it, and go from neighbour to neighbour.
// shortcut: the way is in the page only, a reload starts again; put it in the address if this screen stays.
export function Explore({ session, kb, t }) {
  const [found, setFound] = useState(null);
  const [typed, setTyped] = useState("");
  const [way, setWay] = useState([]); // the nodes opened, { seed, name }; the last one is in the middle
  const title = useRef(null);
  useEffect(() => {
    session.call("graph.names", { kb }).then(setFound, (error) => setFound({ error: problem(error) }));
  }, [session, kb]);
  const here = way.at(-1);
  useEffect(() => {
    if (here) title.current?.focus(); // what was clicked is gone
  }, [here]);
  const transport = useMemo(() => here && session.view("subgraph", here.seed, kb), [session, kb, here]);
  const go = ({ id, name }) => {
    const seed = seedOf(id);
    const seen = way.findIndex((step) => step.seed === seed);
    setWay(seen < 0 ? [...way, { seed, name }] : way.slice(0, seen + 1));
  };
  if (!found || found.error) return <Waiting message={found?.error} />;

  if (here) {
    return (
      <section>
        <nav class="crumbs" aria-label={t("explore.way")}>
          <button type="button" class="link" data-testid="back" onClick={() => setWay([])}>
            {t("explore.title")}
          </button>
          {way.slice(0, -1).map((step, i) => (
            <button type="button" class="link" key={i} onClick={() => setWay(way.slice(0, i + 1))}>
              <bdi>{step.name}</bdi>
            </button>
          ))}
        </nav>
        <h1 ref={title} tabIndex={-1} data-testid="title">
          <bdi>{here.name}</bdi>
        </h1>
        <Subgraph
          key={here.seed}
          transport={transport}
          draw={drawGraph}
          go={go}
        />
      </section>
    );
  }
  const words = fold(typed).split(/\s+/).filter(Boolean);
  const names = found.names.filter((n) => {
    const all = fold([n.name, ...n.aliases].join(" "));
    return words.every((word) => all.includes(word));
  });
  return (
    <>
      <h1>{t("explore.title")}</h1>
      {found.names.length === 0 ? (
        <p class="lead">{t("explore.empty")}</p>
      ) : (
        <>
          <label class="setting">
            {t("explore.search")}{" "}
            <input type="search" data-testid="search" value={typed} onInput={(event) => setTyped(event.currentTarget.value)} />
          </label>
          <p class="muted" role="status">
            {t(names.length > FIRST ? "explore.cut" : "explore.count", { count: names.length, shown: FIRST })}
          </p>
          <ul class="rows" data-testid="names">
            {names.slice(0, FIRST).map((n) => (
              <li key={n.seed}>
                <button type="button" class="open" onClick={() => setWay([n])}>
                  <span class="what">
                    <strong>
                      <bdi>{n.name}</bdi>
                    </strong>
                    <span class="muted">{t(`subgraph.${n.label}`)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
