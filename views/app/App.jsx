import { useEffect, useState } from "preact/hooks";
import { problem, speak, translator } from "../shared/i18n.js";
import { Emblem, Waiting } from "../shared/parts.jsx";
import { AllowFolders } from "./AllowFolders.jsx";
import { chatOf } from "./Dialogue.jsx";
import { ERRORS } from "./Errors.jsx";
import { Setup } from "./Setup.jsx";
import { SCREENS, screenOf } from "./screens.js";

const NO_KB = "-";
export const KEEP_ALIVE_MS = 60_000; // well under the daemon's idle timeout (15 minutes)

const RETRY_MS = 1000;

// Route: #/<kb_id or ->/<screen>/<object>.
export function parseRoute(hash) {
  const [kb = NO_KB, screen = "", ...rest] = hash.replace(/^#\/?/, "").split("/");
  return { kb: kb === NO_KB ? "" : kb, screen, obj: rest.join("/") };
}

export function routeOf({ kb, screen, obj }) {
  return `#/${kb || NO_KB}/${screen}${obj ? `/${obj}` : ""}`;
}

// The next route, with `from`: the conversation the user just left for this screen, if any.
export function after(before, next) {
  if (next.kb !== before.kb) return next;
  if (next.screen === before.screen) return { ...next, from: before.from };
  return { ...next, from: before.screen === "dialogue" ? chatOf(before.obj) : "" };
}

const browserLang = () => (globalThis.navigator?.language || "en").slice(0, 2);

export function App({ open, env = window }) {
  const [state, setState] = useState({ session: null, settings: null, bases: [], error: null });
  const [route, setRoute] = useState(() => parseRoute(env.location.hash)); // and `from`, see `after`
  const [opened, setOpened] = useState({}); // base id -> the result of kb.open, or its error
  const [update, setUpdate] = useState(null); // a newer release, unless the user turned the look off
  const [refused, setRefused] = useState(""); // the folder of a base where the system refused a write
  const [broken, setBroken] = useState(false); // an internal error came: the log says more
  const { session, settings, bases, error } = state;

  useEffect(() => {
    if (!session) return;
    session.onRefused = setRefused;
    session.onInternal = () => setBroken(true);
  }, [session]);
  useEffect(() => setRefused(""), [route.kb, route.screen]);

  useEffect(() => {
    let live = true;
    open()
      .then(async (next) => {
        const [found, listed] = await Promise.all([next.call("settings.get"), next.call("kb.list")]);
        if (live) setState({ session: next, settings: found, bases: listed.bases, error: null });
      })
      .catch((failure) => live && setState((before) => ({ ...before, error: failure })));
    const follow = () => setRoute((before) => after(before, parseRoute(env.location.hash)));
    env.addEventListener("hashchange", follow);
    return () => {
      live = false;
      env.removeEventListener("hashchange", follow);
    };
  }, []);

  // The app's own window: the next `tct app` or right-click shows its screen here.
  useEffect(() => {
    if (!session?.nextAddress) return;
    let live = true;
    (async () => {
      while (live) {
        try {
          const url = await session.nextAddress();
          if (!live || !url) continue;
          // The hash alone keeps what is typed and not sent. A daemon that restarted needs a new session.
          const over = await session.call("settings.get").then(() => false, (failure) => failure.code === "bad_token");
          if (over) env.location.replace(url);
          else env.location.hash = new URL(url).hash || env.location.hash;
        } catch (failure) {
          if (failure.code === "bad_token") return; // the next launch opens a window
          await new Promise((next) => setTimeout(next, RETRY_MS)); // the daemon is starting again
        }
      }
    })();
    return () => {
      live = false;
    };
  }, [session]);

  // The daemon stops after a quiet while with no client: an open app is a client, even on a
  // screen that calls nothing for minutes (a long read, a draft). The lock is never released: a
  // browser does not freeze a page that holds one.
  useEffect(() => {
    if (!session) return;
    const timer = setInterval(() => session.renew().catch(() => {}), KEEP_ALIVE_MS);
    navigator.locks?.request("tct.app.open", { mode: "shared" }, () => new Promise(() => {}));
    return () => clearInterval(timer);
  }, [session]);

  // Once per opening, unless the user turned it off. No answer (offline) says nothing.
  const looks = settings?.check_updates;
  useEffect(() => {
    if (session && looks) session.call("update.check").then((found) => found.latest && setUpdate(found), () => {});
  }, [session, looks]);

  const refreshBases = () =>
    session.call("kb.list").then((listed) => setState((before) => ({ ...before, bases: listed.bases })));
  // The engine knows a base once it is open: open the route's base (by id) once.
  useEffect(() => {
    if (!session || !route.kb || (route.kb in opened && !(opened[route.kb] instanceof Error))) return;
    session.call("kb.open", { path: route.kb }).then(
      (found) => {
        setOpened((before) => ({ ...before, [route.kb]: found }));
        if (!bases.some((base) => base.kb_id === route.kb)) refreshBases(); // made since the page opened
      },
      (failure) => setOpened((before) => ({ ...before, [route.kb]: failure })),
    );
  }, [session, route.kb]);

  const lang = settings?.language || browserLang(); // the app's chrome
  speak(lang); // what the views say while they read
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  useEffect(() => {
    // on a narrow window the tabs scroll: the current one stays in sight
    document.querySelector('nav [aria-current="page"]')?.scrollIntoView?.({ inline: "center", block: "nearest" });
  }, [session, lang, route.screen, route.kb]);
  const name = bases.find((base) => base.kb_id === route.kb)?.name;
  useEffect(() => {
    document.title = name ? `${name} - telcontar` : "telcontar";
  }, [name]);
  const t = translator(lang);

  if (error)
    return (
      <div class="app alone">
        <Emblem size={96} />
        <p role="alert" data-testid="app-error">
          {error.code === "bad_token" ? t("app.session_over") : problem(error)}
        </p>
      </div>
    );
  if (!session)
    return (
      <div class="app alone">
        <Waiting />
      </div>
    );
  // After a change of settings or of the base's pin: read both again.
  const refresh = async () => {
    const found = await session.call("settings.get");
    setState((before) => ({ ...before, settings: found }));
    if (route.kb) {
      const again = await session.call("kb.open", { path: route.kb });
      setOpened((before) => ({ ...before, [route.kb]: again }));
    }
  };
  // The first run: the setup wizard, its first step the language (AL5b).
  if (!settings.language) {
    return (
      <main class="app">
        <Setup
          session={session}
          language={null}
          done={async (made) => {
            await Promise.all([refresh(), refreshBases()]);
            if (made.kb_id) env.location.hash = routeOf({ kb: made.kb_id, screen: "dashboard" });
          }}
        />
      </main>
    );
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
  if (current.needsKb && !route.kb)
    body = (
      <>
        <p class="lead" data-testid="no-base">
          {t("app.no_base")}
        </p>
        <button type="button" class="main" onClick={() => navigate({ screen: "bases" })}>
          {t("app.bases")}
        </button>
      </>
    );
  else if (current.needsKb && state_of_kb instanceof Error)
    body = <Waiting message={problem(state_of_kb)} />;
  else if (current.needsKb && !state_of_kb) body = <Waiting />;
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
        update={update}
        t={translator(screenLang)}
      />
    );
  }

  const link = (screen) => (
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
  );
  return (
    <div class="app">
      <header class="app-header">
        <div class="brand">
          <Emblem size={32} />
          <span>telcontar</span>
        </div>
        <select
          aria-label={t("app.base")}
          data-testid="base-picker"
          hidden={!bases.some((base) => base.exists)}
          value={bases.some((base) => base.kb_id === route.kb && base.exists) ? route.kb : ""}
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
        {/* the base's own screens, then what concerns them all */}
        <nav aria-label={t("app.base")}>{SCREENS.filter((screen) => screen.needsKb && screen.tab !== false).map(link)}</nav>
        <nav aria-label="telcontar">{SCREENS.filter((screen) => !screen.needsKb).map(link)}</nav>
        {broken && (
          <button
            type="button"
            class="newer"
            data-testid="to-errors"
            onClick={() => {
              setBroken(false);
              navigate({ screen: "settings", obj: ERRORS });
            }}
          >
            {t("settings.errors_see")}
          </button>
        )}
        {update && (
          <button type="button" class="newer" data-testid="to-update" onClick={() => navigate({ screen: "settings" })}>
            {t("app.newer", { version: update.latest })}
          </button>
        )}
      </header>
      <main data-testid={`screen-${current.id}`} lang={screenLang}>
        {route.from && (
          <button
            type="button"
            class="back"
            data-testid="to-dialogue"
            onClick={() => navigate({ screen: "dialogue", obj: route.from })}
          >
            {t("app.to_dialogue")}
          </button>
        )}
        {/* the bases screen asks for itself, with the profile of the new base */}
        {refused && current.id !== "bases" && (
          <AllowFolders key={refused} session={session} base={{ path: refused }} t={t} />
        )}
        {body}
      </main>
    </div>
  );
}
