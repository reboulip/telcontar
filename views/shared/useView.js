import { useEffect, useState } from "preact/hooks";

// The envelope of a view, and one way to act: `act` shows the refusal instead of throwing.
export function useView(transport) {
  const [envelope, setEnvelope] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const report = (error) => setMessage(`${error.code}: ${error.message}`);
  const lang = envelope?.lang;

  // Screen readers pick their voice from the language of the page.
  useEffect(() => {
    if (lang) document.documentElement.lang = lang;
  }, [lang]);

  useEffect(() => {
    transport.onData(setEnvelope);
    transport.load().then(setEnvelope, report);
  }, [transport]);

  const act = async (action, args, done = "") => {
    setBusy(true);
    setMessage("");
    let ok = true;
    try {
      setEnvelope(await transport.act(action, args));
      setMessage(done);
    } catch (error) {
      report(error);
      ok = false;
    }
    setBusy(false);
    return ok;
  };
  return { envelope, message, busy, act, tell: transport.tell };
}
