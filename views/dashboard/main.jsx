import { App } from "@modelcontextprotocol/ext-apps";
import { render } from "preact";
import { createTransport } from "../shared/adapter.js";
import "../shared/view.css";
import { Dashboard } from "./Dashboard.jsx";

const transport = createTransport({ page: "dashboard", App, location, history, fetch: fetch.bind(window) });
render(<Dashboard transport={transport} />, document.getElementById("root"));
