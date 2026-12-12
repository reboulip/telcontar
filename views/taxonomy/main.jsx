import { App } from "@modelcontextprotocol/ext-apps";
import { render } from "preact";
import { createTransport } from "../shared/adapter.js";
import "../shared/view.css";
import { TaxonomyEditor } from "./TaxonomyEditor.jsx";

const transport = createTransport({ page: "taxonomy", App, location, history, fetch: fetch.bind(window) });
render(<TaxonomyEditor transport={transport} />, document.getElementById("root"));
