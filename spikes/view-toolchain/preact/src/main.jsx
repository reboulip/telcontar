import { App } from "@modelcontextprotocol/ext-apps";
import { render } from "preact";
import { createTransport } from "../../shared/adapter.js";
import "../../shared/view.css";
import { PlanReview } from "./PlanReview.jsx";

const transport = createTransport({ App, location, fetch: fetch.bind(window) });
render(<PlanReview transport={transport} />, document.getElementById("root"));
