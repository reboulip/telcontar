import { useEffect, useState } from "preact/hooks";
import { problem } from "./i18n.js";

// The envelope of a view, and one way to act: `act` shows the refusal instead of throwing and
// gives the new envelope, or null. `done` is the message, or makes it from the new envelope.
export function useView(transport) {
  const [envelope, setEnvelope] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const report = (error) => setMessage(problem(error));
  const lang = envelope?.lang;

  // Screen readers pick their voice from the language of the page.
  useEffect(() => {
    if (lang) document.documentElement.lang = lang;
  }, [lang]);

  useEffect(() => {
    const stop = transport.onData(setEnvelope);
    transport.load().then(setEnvelope, report);
    return stop; // a screen the app leaves stops polling
  }, [transport]);

  const act = async (action, args, done = "") => {
    setBusy(true);
    setMessage("");
    let next = null;
    try {
      next = await transport.act(action, args);
      setEnvelope(next);
      setMessage(typeof done === "function" ? done(next) : done);
    } catch (error) {
      report(error);
    }
    setBusy(false);
    return next;
  };
  const reload = () => transport.load().then(setEnvelope, report);
  return { envelope, message, busy, act, reload, tell: transport.tell };
}
