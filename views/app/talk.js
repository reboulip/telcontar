// The conversation the user is in, for each base: another screen and back finds it again.
// {chat: the id of the conversation, draft: what the user would say next}
const talks = new WeakMap(); // session -> {base id -> talk}

export function talkOf(session, kb) {
  if (!talks.has(session)) talks.set(session, {});
  return (talks.get(session)[kb] ||= { chat: null, draft: "" });
}
