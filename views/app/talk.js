// The conversation the user is in, for each base: another screen and back finds it again.
// {chat: the id of the conversation, draft: what the user would say next, analysis: the job of the
// analysis started here ({prepare or serve: job id, depth}), until the user closes it,
// profile: the draft {header, body} of the assistant, for the editor}
const talks = new WeakMap(); // session -> {base id -> talk}

export function talkOf(session, kb) {
  if (!talks.has(session)) talks.set(session, {});
  return (talks.get(session)[kb] ||= { chat: null, draft: "", analysis: null, profile: null });
}
