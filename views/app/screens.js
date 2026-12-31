// The app's screens, in their order (app-runtime.md: the seven screens and the dialogue). A screen is
// { id, area, component, needsKb } and gets
// { session, kb, lang, route, navigate, refreshBases, refresh, t }.
// `tab: false`: the dashboard leads to it (a trial).
// `area` names its strings (views/shared/strings/<area>.*.json, lower-case letters only).
import { Bases } from "./Bases.jsx";
import { Dialogue } from "./Dialogue.jsx";
import { Explore } from "./Explore.jsx";
import { Journal } from "./Journal.jsx";
import { Plans } from "./Plans.jsx";
import { Reviews } from "./Reviews.jsx";
import { Settings } from "./Settings.jsx";
import { Status } from "./Status.jsx";
import { Taxonomy } from "./Taxonomy.jsx";

export const SCREENS = [
  { id: "bases", area: "bases", component: Bases, needsKb: false },
  { id: "dashboard", area: "dashboard", component: Status, needsKb: true },
  { id: "dialogue", area: "dialogue", component: Dialogue, needsKb: true },
  { id: "plans", area: "app", component: Plans, needsKb: true },
  { id: "taxonomy", area: "taxonomy", component: Taxonomy, needsKb: true },
  { id: "reviews", area: "app", component: Reviews, needsKb: true },
  { id: "journal", area: "journal", component: Journal, needsKb: true },
  { id: "explore", area: "explore", component: Explore, needsKb: true, tab: false },
  { id: "settings", area: "settings", component: Settings, needsKb: false },
];

export const screenOf = (id) => SCREENS.find((screen) => screen.id === id);
