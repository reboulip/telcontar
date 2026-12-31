// The conversation the user is in, for each base: another screen and back finds it again.
// {chat: the id of the last one open, draft: what the user would say next, {chat, text}, analysis: the job of the
// analysis started here ({prepare or serve: job id, depth}), until the user closes it,
// health: the check of the base since the app is open (a promise),
// byHand: what the user typed about a document, not saved yet {doc, typed},
// bundles: the ticks of the list of bundles, not confirmed yet {ticks, picks},
// profile: what the editor shows on its next visit, the draft {header, body} of the assistant or the
// user's unsaved text {header, body, digest}}
const talks = new WeakMap(); // session -> {base id -> talk}

export function talkOf(session, kb) {
  if (!talks.has(session)) talks.set(session, {});
  return (talks.get(session)[kb] ||= { chat: null, draft: null, analysis: null, health: null, byHand: null, bundles: {}, profile: null });
}
