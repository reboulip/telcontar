import cytoscape from "cytoscape";

// The canvas: Cytoscape's built-in cose layout, no extension. It returns how to remove it.
export function drawGraph(container, nodes, relations, seeds, onOpen) {
  const graph = cytoscape({
    container,
    elements: [
      ...nodes.map((n) => ({ data: { id: n.id, name: n.name }, classes: seeds.has(n.id) ? "seed" : "" })),
      ...relations.map((r) => ({ data: { id: `r:${r.id}`, source: r.src, target: r.dst, type: r.type } })),
    ],
    layout: { name: "cose", animate: false },
    style: [
      { selector: "node", style: { label: "data(name)", "font-size": 10, "background-color": "#7a8aa0" } },
      { selector: "node.seed", style: { "background-color": "#2f6fb0" } },
      { selector: "edge", style: { label: "data(type)", "font-size": 8, "curve-style": "bezier", "target-arrow-shape": "triangle", width: 1 } },
    ],
  });
  graph.on("tap", "node", (event) => onOpen(event.target.id()));
  return () => graph.destroy();
}
