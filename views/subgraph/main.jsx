import { App } from "@modelcontextprotocol/ext-apps";
import { render } from "preact";
import { createTransport } from "../shared/adapter.js";
import "../shared/view.css";
import { drawGraph } from "./draw.js";
import { Subgraph } from "./Subgraph.jsx";

const transport = createTransport({ page: "subgraph", App, location, history, fetch: fetch.bind(window) });
render(<Subgraph transport={transport} draw={drawGraph} />, document.getElementById("root"));
