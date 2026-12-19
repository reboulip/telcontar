import { useEffect, useState } from "preact/hooks";
import { translator } from "../shared/i18n.js";
import { FirstRun } from "./FirstRun.jsx";
import { SCREENS, screenOf } from "./screens.js";

const NO_KB = "-";

// Route: #/<kb_id or ->/<screen>/<object>.
export function parseRoute(hash) {
  const [kb = NO_KB, screen = "", ...rest] = hash.replace(/^#\/?/, "").split("/");
  return { kb: kb === NO_KB ? "" : kb, screen, obj: rest.join("/") };
}

export function routeOf({ kb, screen, obj }) {
  return `#/${kb || NO_KB}/${screen}${obj ? `/${obj}` : ""}`;
}

const browserLang = () => (globalThis.navigator?.language || "en").slice(0, 2);

export function App({ open, env = window }) {
  const [state, setState] = useState({ session: null, settings: null, bases: [], error: null });
  const [route, setRoute] = useState(() => parseRoute(env.location.hash));
  const [opened, setOpened] = useState({}); // base id -> true, or the error of kb.open
  const [busy, setBusy] = useState(false);
  const { session, settings, bases, error } = state;

  useEffect(() => {
    let live = true;
    open()
      .then(async (next) => {
        const [found, listed] = await Promise.all([next.call("settings.get"), next.call("kb.list")]);
        if (live) setState({ session: next, settings: found, bases: listed.bases, error: null });
      })
      .catch((failure) => live && setState((before) => ({ ...before, error: failure })));
    const follow = () => setRoute(parseRoute(env.location.hash));
    env.addEventListener("hashchange", follow);
    return () => {
      live = false;
      env.removeEventListener("hashchange", follow);
    };
  }, []);

  // The engine knows a base once it is open: open the route's base (by id) once.
  useEffect(() => {
    if (!session || !route.kb || route.kb in opened) return;
    session.call("kb.open", { path: route.kb }).then(
      () => setOpened((before) => ({ ...before, [route.kb]: true })),
      (failure) => setOpened((before) => ({ ...before, [route.kb]: failure })),
    );
  }, [session, route.kb]);

  const lang = settings?.language || browserLang();
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  const t = translator(lang);

  if (error)
    return (
      <p role="alert" data-testid="app-error">
        {error.code === "bad_token" ? t("app.session_over") : `${error.code}: ${error.message}`}
      </p>
    );
  if (!session) return <p>{t("app.loading")}</p>;
  if (!settings.language) {
    const choose = async (language) => {
      setBusy(true);
      try {
        const saved = await session.call("settings.save", { language });
        setState((before) => ({ ...before, settings: saved }));
      } catch (failure) {
        setState((before) => ({ ...before, error: failure }));
      }
      setBusy(false);
    };
    return <FirstRun choose={choose} busy={busy} />;
  }

  const refreshBases = () =>
    session.call("kb.list").then((listed) => setState((before) => ({ ...before, bases: listed.bases })));
  const navigate = (change) => {
    env.location.hash = routeOf({ ...route, obj: "", ...change });
  };
  const current = screenOf(route.screen) || screenOf(route.kb ? "dashboard" : "bases");
  const state_of_kb = route.kb ? opened[route.kb] : undefined;
  let body;
  if (current.needsKb && !route.kb) body = <p data-testid="no-base">{t("app.no_base")}</p>;
  else if (current.needsKb && state_of_kb instanceof Error)
    body = <p role="alert">{`${state_of_kb.code}: ${state_of_kb.message}`}</p>;
  else if (current.needsKb && state_of_kb !== true) body = <p>{t("app.loading")}</p>;
  else {
    const Screen = current.component;
    body = (
      <Screen
        session={session}
        kb={route.kb}
        lang={lang}
        route={route}
        navigate={navigate}
        refreshBases={refreshBases}
        t={t}
      />
    );
  }

  return (
    <div class="app">
      <header class="app-header">
        <label>
          {t("app.base")}{" "}
          <select
            data-testid="base-picker"
            value={route.kb}
            onChange={(event) =>
              navigate({
                kb: event.currentTarget.value,
                screen: current.needsKb ? current.id : "dashboard",
              })
            }
          >
            <option value="">{t("app.pick_base")}</option>
            {bases
              .filter((base) => base.exists)
              .map((base) => (
                <option key={base.kb_id} value={base.kb_id}>
                  {base.name || base.root}
                </option>
              ))}
          </select>
        </label>
        <nav aria-label="telcontar">
          {SCREENS.map((screen) => (
            <button
              type="button"
              key={screen.id}
              data-testid={`nav-${screen.id}`}
              aria-current={screen.id === current.id ? "page" : undefined}
              disabled={screen.needsKb && !route.kb}
              onClick={() => navigate({ screen: screen.id })}
            >
              {t(`app.${screen.id}`)}
            </button>
          ))}
        </nav>
      </header>
      <main data-testid={`screen-${current.id}`}>{body}</main>
    </div>
  );
}
