import { App } from "@modelcontextprotocol/ext-apps";
import { render } from "preact";
import { createTransport } from "../shared/adapter.js";
import "../shared/view.css";
import { BatchReview } from "./BatchReview.jsx";

const transport = createTransport({ page: "review", App, location, history, fetch: fetch.bind(window) });
render(<BatchReview transport={transport} />, document.getElementById("root"));
