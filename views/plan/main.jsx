import { App } from "@modelcontextprotocol/ext-apps";
import { render } from "preact";
import { createTransport } from "../shared/adapter.js";
import "../shared/view.css";
import { PlanReview } from "./PlanReview.jsx";

const transport = createTransport({ page: "plan", App, location, history, fetch: fetch.bind(window) });
render(<PlanReview transport={transport} />, document.getElementById("root"));
