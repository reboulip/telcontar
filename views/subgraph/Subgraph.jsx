import { useEffect, useRef, useState } from "preact/hooks";
import { problem as refusal, translator } from "../shared/i18n.js";
import { Path, Waiting } from "../shared/parts.jsx";
import { useView } from "../shared/useView.js";

// A passage is named by its place ("section=1.6"): read as "section 1.6".
const name = (node) =>
  String(node.properties.name || node.properties.pref_label || node.id).replace(/^(\w+)=(?=\S+$)/, "$1 ");

// What a click opens: a document's record, a passage's text, a concept. Other nodes show their
// own properties, which the graph already holds.
function opening(node, relations) {
  if (node.label === "Document") return ["doc", { doc: node.id }];
  if (node.label === "Concept") return ["concept", { concept: node.id }];
  if (node.label === "Fragment") {
    const part = relations.find((r) => r.type === "PART_OF" && r.src === node.id);
    if (part) return ["text", { doc: part.dst, fragments: [node.id] }];
  }
  return null;
}

function Panel({ shown, t }) {
  const { node, opened } = shown;
  if (opened?.fragments) {
    return opened.fragments.map((f) => (
      <p key={f.fragment_id} dir="auto" data-testid="passage">
        {f.text}
      </p>
    ));
  }
  if (opened?.fields) {
    return (
      <>
        <p>
          <Path path={opened.path} />
        </p>
        <dl>
          {Object.entries(opened.fields).map(([field, value]) => [
            <dt key={`${field}-t`}>{t.code("subgraph.field_", field)}</dt>,
            <dd key={`${field}-d`} dir="auto">
              {String(value.value ?? "")}
              {value.source && <span class="muted"> ({value.source})</span>}
            </dd>,
          ])}
        </dl>
      </>
    );
  }
  if (opened?.pref_label) {
    return (
      <p dir="auto">
        {opened.definition || opened.pref_label}
      </p>
    );
  }
  return (
    <dl>
      {/* its name is the title of the panel, its id means nothing to a reader */}
      {Object.entries(node.properties).filter(([key]) => key !== "id" && key !== "name").map(([key, value]) => [
        <dt key={`${key}-t`}>{t.code("subgraph.field_", key)}</dt>,
        <dd key={`${key}-d`} dir="auto">
          {typeof value === "string" ? t.code("subgraph.value_", value) : JSON.stringify(value)}
        </dd>,
      ])}
    </dl>
  );
}

// `data` is the result of graph.subgraph. `draw` puts the graph on a canvas; without it (tests,
// no canvas) the list alone is the view, and it is always the keyboard path. With `go` (browsing the
// graph) a click on another node goes there, and the node in the middle says what it is.
export function Subgraph({ transport, draw, go }) {
  const { envelope, message } = useView(transport);
  const [shown, setShown] = useState(null);
  const [problem, setProblem] = useState("");
  const canvas = useRef(null);
  const data = envelope?.data;
  // The canvas keeps the `open` of its last redraw; it reads the graph of the latest poll.
  const latest = useRef(data);
  latest.current = data;

  const open = async (id) => {
    const { nodes, relations } = latest.current;
    const node = nodes.find((n) => n.id === id);
    if (!node) return;
    if (go && !latest.current.seeds.includes(id)) return go({ id, name: name(node) });
    const asked = opening(node, relations);
    setProblem("");
    if (!asked) return setShown({ node, opened: null });
    try {
      const next = await transport.act(asked[0], asked[1]);
      setShown({ node, opened: next.opened });
    } catch (error) {
      setProblem(refusal(error));
    }
  };

  // What `draw` receives, as text: a poll that brings the same graph must not redraw it, or the
  // user's zoom, pan and dragged nodes are lost.
  const shape = data
    ? JSON.stringify([
        data.nodes.map((n) => [n.id, name(n)]),
        data.relations.map((r) => [r.src, r.dst, r.type]),
        data.seeds,
      ])
    : "";

  useEffect(() => {
    if (!draw || !data || !canvas.current) return undefined;
    const nodes = data.nodes.map((n) => ({ id: n.id, name: name(n) }));
    const ids = new Set(nodes.map((n) => n.id));
    const relations = data.relations.filter((r) => ids.has(r.src) && ids.has(r.dst));
    const words = translator(envelope.lang);
    const named = relations.map((r) => ({ ...r, type: words.code("subgraph.link_", r.type) }));
    return draw(canvas.current, nodes, named, new Set(data.seeds), open);
  }, [shape, draw]);

  const middle = go && data?.nodes.length > 0 && data.seeds[0];
  useEffect(() => {
    if (middle) open(middle);
  }, [middle]);

  if (!envelope) return <Waiting message={message} />;
  const say = translator(envelope.lang);
  const t = (key, values) => say(`subgraph.${key}`, values);
  const byId = Object.fromEntries(data.nodes.map((n) => [n.id, n]));

  return (
    <>
      {!go && <h1 data-testid="title">{t("title")}</h1>}
      {data.truncated && <p class="warn">{t("truncated")}</p>}
      {!data.nodes.length && <p data-testid="empty">{t("empty")}</p>}
      {draw && <div ref={canvas} class="graph" aria-hidden="true" />}
      <div class="columns">
        <div>
          <h2>{t("nodes")}</h2>
          <ul>
            {data.nodes.map((node) => (
              <li key={node.id}>
                <button class="link" data-testid={`node-${node.id}`} onClick={() => open(node.id)}>
                  <bdi>{name(node)}</bdi>
                </button>{" "}
                <span class="muted">{say.code("subgraph.", node.label)}</span>
              </li>
            ))}
          </ul>
          <details class="fold" open={data.relations.length <= 8} hidden={!data.relations.length}>
          <summary>{t("relations")}</summary>
          <ul>
            {data.relations.map((r) => (
              <li key={r.id}>
                <bdi>{byId[r.src] ? name(byId[r.src]) : r.src}</bdi>{" "}
                <span class="muted">{say.code("subgraph.link_", r.type)}</span>{" "}
                <bdi>{byId[r.dst] ? name(byId[r.dst]) : r.dst}</bdi>
              </li>
            ))}
          </ul>
          </details>
        </div>
        {shown && (
          <aside data-testid="panel" aria-live="polite">
            <h2>
              <bdi>{name(shown.node)}</bdi>
            </h2>
            <p class="muted">{say.code("subgraph.", shown.node.label)}</p>
            <Panel shown={shown} t={say} />
          </aside>
        )}
      </div>
      <p role="status" data-testid="result">
        {problem || message}
      </p>
    </>
  );
}
