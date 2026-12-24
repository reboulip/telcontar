// The app page (`tct app`). No MCP SDK here: the app talks to the daemon over /api only.
import { render } from "preact";
import "../shared/view.css";
import "./app.css";
import { App } from "./App.jsx";
import { openSession } from "./session.js";

const open = () =>
  openSession({ location, history, fetch: fetch.bind(window), storage: sessionStorage });
render(<App open={open} />, document.getElementById("root"));
