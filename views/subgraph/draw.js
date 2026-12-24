import cytoscape from "cytoscape";

const font = { "font-family": "Roboto, sans-serif", color: "#dde2ea" };

// The canvas: Cytoscape's built-in cose layout, no extension. It returns how to remove it.
// Gold: what the answer cites. Silver: what is around it.
export function drawGraph(container, nodes, relations, seeds, onOpen) {
  const graph = cytoscape({
    container,
    elements: [
      ...nodes.map((n) => ({ data: { id: n.id, name: n.name }, classes: seeds.has(n.id) ? "seed" : "" })),
      ...relations.map((r) => ({ data: { id: `r:${r.id}`, source: r.src, target: r.dst, type: r.type } })),
    ],
    layout: {
      name: "cose", animate: false, randomize: false, padding: 40, componentSpacing: 60,
      nodeDimensionsIncludeLabels: true, nodeRepulsion: () => 40000, idealEdgeLength: () => 80, edgeElasticity: () => 60,
    },
    minZoom: 0.3,
    maxZoom: 1.6,
    style: [
      {
        selector: "node",
        style: {
          ...font, label: "data(name)", "font-size": 13, width: 15, height: 15, "background-color": "#7f899a",
          "text-valign": "bottom", "text-margin-y": 5, "text-wrap": "ellipsis", "text-max-width": 150,
          "text-outline-color": "#171b22", "text-outline-width": 2, "min-zoomed-font-size": 7,
        },
      },
      { selector: "node.seed", style: { width: 21, height: 21, shape: "diamond", "background-color": "#c8a951" } },
      { selector: "node:active", style: { "overlay-color": "#c8a951", "overlay-opacity": 0.2 } },
      {
        selector: "edge",
        style: {
          ...font, color: "#929bab", label: "data(type)", "font-size": 11, width: 1, "line-color": "#454d5b",
          "curve-style": "bezier", "target-arrow-shape": "triangle", "target-arrow-color": "#454d5b", "arrow-scale": 0.8,
          "text-rotation": "autorotate", "text-outline-color": "#171b22", "text-outline-width": 2, "min-zoomed-font-size": 8,
        },
      },
    ],
  });
  // The frame is wide: a tall drawing is laid on its side, so that its labels are readable.
  const { w, h } = graph.elements().boundingBox();
  if (h > w) {
    const at = Object.fromEntries(graph.nodes().map((n) => [n.id(), { ...n.position() }]));
    graph.nodes().positions((n) => ({ x: at[n.id()].y * 1.3, y: at[n.id()].x }));
    graph.fit(undefined, 40);
  }
  graph.on("tap", "node", (event) => onOpen(event.target.id()));
  return () => graph.destroy();
}
