import { App } from "@modelcontextprotocol/ext-apps";
import { render } from "preact";
import { createTransport } from "../shared/adapter.js";
import "../shared/view.css";
import { BundleCompare } from "./BundleCompare.jsx";

const transport = createTransport({ page: "bundle", App, location, history, fetch: fetch.bind(window) });
render(<BundleCompare transport={transport} />, document.getElementById("root"));
