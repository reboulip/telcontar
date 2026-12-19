// The app's screens, in their order (app-runtime.md: the seven screens). A screen is
// { id, area, component, needsKb } and gets { session, kb, lang, route, navigate, t }.
// `area` names its strings (views/shared/strings/<area>.*.json, lower-case letters only).
// The dialogue screen joins this list later.
import { Placeholder } from "./Placeholder.jsx";
import { Plans } from "./Plans.jsx";
import { Reviews } from "./Reviews.jsx";
import { Taxonomy } from "./Taxonomy.jsx";

export const SCREENS = [
  { id: "bases", area: "app", component: Placeholder, needsKb: false },
  { id: "dashboard", area: "app", component: Placeholder, needsKb: true },
  { id: "plans", area: "app", component: Plans, needsKb: true },
  { id: "taxonomy", area: "taxonomy", component: Taxonomy, needsKb: true },
  { id: "reviews", area: "app", component: Reviews, needsKb: true },
  { id: "journal", area: "app", component: Placeholder, needsKb: true },
  { id: "settings", area: "app", component: Placeholder, needsKb: false },
];

export const screenOf = (id) => SCREENS.find((screen) => screen.id === id);
