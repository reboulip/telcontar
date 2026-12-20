import { useEffect, useState } from "preact/hooks";
import { translator } from "../shared/i18n.js";
import { Setup } from "./Setup.jsx";
import { SCREENS, screenOf } from "./screens.js";

const NO_KB = "-";
export const KEEP_ALIVE_MS = 60_000; // well under the daemon's idle timeout (15 minutes)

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
  const [opened, setOpened] = useState({}); // base id -> the result of kb.open, or its error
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

  // The daemon stops after a quiet while with no client: an open app is a client, even on a
  // screen that calls nothing for minutes (a long read, a draft).
  useEffect(() => {
    if (!session) return;
    const timer = setInterval(() => session.call("settings.get").catch(() => {}), KEEP_ALIVE_MS);
    return () => clearInterval(timer);
  }, [session]);

  // The engine knows a base once it is open: open the route's base (by id) once.
  useEffect(() => {
    if (!session || !route.kb || (route.kb in opened && !(opened[route.kb] instanceof Error))) return;
    session.call("kb.open", { path: route.kb }).then(
      (found) => setOpened((before) => ({ ...before, [route.kb]: found })),
      (failure) => setOpened((before) => ({ ...before, [route.kb]: failure })),
    );
  }, [session, route.kb]);

  const lang = settings?.language || browserLang(); // the app's chrome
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
  // After a change of settings or of the base's pin: read both again.
  const refresh = async () => {
    const found = await session.call("settings.get");
    setState((before) => ({ ...before, settings: found }));
    if (route.kb) {
      const again = await session.call("kb.open", { path: route.kb });
      setOpened((before) => ({ ...before, [route.kb]: again }));
    }
  };
  const refreshBases = () =>
    session.call("kb.list").then((listed) => setState((before) => ({ ...before, bases: listed.bases })));
  // The first run: the setup wizard, its first step the language (AL5b).
  if (!settings.language) {
    return <Setup session={session} language={null} done={() => Promise.all([refresh(), refreshBases()])} />;
  }

  const navigate = (change) => {
    env.location.hash = routeOf({ ...route, obj: "", ...change });
  };
  const current = screenOf(route.screen) || screenOf(route.kb ? "dashboard" : "bases");
  const state_of_kb = route.kb ? opened[route.kb] : undefined;
  // A base's language pin wins on that base's screens (the user chose it for the base).
  const pinned = current.needsKb && state_of_kb && !(state_of_kb instanceof Error) ? state_of_kb.lang : null;
  const screenLang = pinned || lang;
  let body;
  if (current.needsKb && !route.kb) body = <p data-testid="no-base">{t("app.no_base")}</p>;
  else if (current.needsKb && state_of_kb instanceof Error)
    body = <p role="alert">{`${state_of_kb.code}: ${state_of_kb.message}`}</p>;
  else if (current.needsKb && !state_of_kb) body = <p>{t("app.loading")}</p>;
  else {
    const Screen = current.component;
    body = (
      <Screen
        key={route.kb} // a screen's state belongs to its base: another base starts it again
        session={session}
        kb={route.kb}
        lang={screenLang}
        route={route}
        navigate={navigate}
        refreshBases={refreshBases}
        refresh={refresh}
        t={translator(screenLang)}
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
      <main data-testid={`screen-${current.id}`} lang={screenLang}>
        {body}
      </main>
    </div>
  );
}
