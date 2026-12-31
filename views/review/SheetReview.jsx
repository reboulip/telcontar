import { useEffect, useRef, useState } from "preact/hooks";
import { translator } from "../shared/i18n.js";
import { Markdown } from "../shared/Markdown.jsx";

// `view` is what useView gives, its data the result of sheet.review: accept a section as it is, or say
// what to write again.
export function SheetReview({ view }) {
  const { envelope, message, busy, act, tell } = view;
  const [writing, setWriting] = useState(null); // the section the user comments on
  const [comment, setComment] = useState("");
  const [seen, setSeen] = useState(""); // the message of the act before: not said again while one writes
  const title = useRef(null);
  const box = useRef(null);
  useEffect(() => {
    if (writing) box.current?.focus();
  }, [writing]);
  const say = translator(envelope.lang);
  const t = (key, values) => say(`sheet.${key}`, values);
  const rows = envelope.data.rows;
  const open = rows.filter((row) => !row.decided);
  const later = rows.filter((row) => row.decided === "commented");
  const accepted = rows.filter((row) => row.decided === "confirmed");

  const decide = async (chosen, words = "") => {
    const decisions = chosen.map(({ name, text }) => ({ name, text, comment: words }));
    const missed = (next) => decisions.filter(({ name, text }) => next.data.rows.find((r) => r.name === name)?.text !== text).length;
    const next = await act("decide", { decisions }, (after) => (missed(after) ? t("changed") : t(words ? "noted" : "saved")));
    if (!next || missed(next)) return;
    setWriting(null);
    title.current?.focus(); // the buttons clicked are gone
    const again = next.data.rows.filter((row) => row.decided === "commented");
    // the app keeps one message: it holds every comment
    if (words) tell(again.map((row) => t("told_comment", { section: t(row.name), comment: row.comment })).join("\n"));
    else if (next.data.rows.every((row) => row.decided === "confirmed")) tell(t("told_done"));
  };
  const write = (row) => {
    setWriting(row.name);
    setSeen(message);
    setComment(row.comment);
  };

  // the bar at the bottom would cover the comment and its button
  const news = writing && message === seen ? "" : message;
  const all = open.length > 1 && !writing;

  const section = (row) => (
    <li key={row.name} data-testid={`section-${row.name}`}>
      {!row.text.startsWith("#") && <h3>{t(row.name)}</h3>}
      <Markdown text={row.text} />
      {row.comment && writing !== row.name && <p class="muted">{t("your_comment", { comment: row.comment })}</p>}
      {writing === row.name ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            decide([row], comment.trim());
          }}
        >
          <label>
            {t("what")}
            <textarea
              rows={3}
              maxLength={2000}
              data-testid="comment"
              ref={box}
              value={comment}
              onInput={(event) => setComment(event.currentTarget.value)}
            />
          </label>
          <div class="actions">
            <button class="yes" data-testid="send" disabled={busy || !comment.trim()}>
              {t("send")}
            </button>
            <button type="button" onClick={() => setWriting(null)}>
              {t("cancel")}
            </button>
          </div>
        </form>
      ) : (
        <div class="actions">
          {row.decided !== "confirmed" && (
            <button type="button" data-testid={`accept-${row.name}`} aria-label={`${t("accept")} ${t(row.name)}`} disabled={busy || writing} onClick={() => decide([row])}>
              {t("accept")}
            </button>
          )}
          <button type="button" data-testid={`comment-${row.name}`} aria-label={`${t("comment")} ${t(row.name)}`} disabled={busy || writing} onClick={() => write(row)}>
            {t("comment")}
          </button>
        </div>
      )}
    </li>
  );

  return (
    <>
      <h1 data-testid="title" ref={title} tabIndex={-1}>
        {t("title")}
      </h1>
      <p class="lead" data-testid="summary">
        {open.length ? t("summary", { count: open.length }) : t(!rows.length ? "empty" : later.length ? "waiting" : "all_accepted")}
      </p>
      <ul class="rows sheet">{[...open, ...later].map(section)}</ul>
      {accepted.length > 0 && (
        <details class="fold" data-testid="accepted">
          <summary>{t("accepted", { count: accepted.length })}</summary>
          <ul class="rows sheet">{accepted.map(section)}</ul>
        </details>
      )}
      <div class="decision" hidden={!all && !news}>
        {all && (
          <button type="button" class="yes" data-testid="accept-all" disabled={busy} onClick={() => decide(open)}>
            {t("accept_all", { count: open.length })}
          </button>
        )}
        <p role="status" data-testid="result">
          {news}
        </p>
      </div>
    </>
  );
}
