import { useEffect, useState } from "preact/hooks";
import { BundleCompare } from "../bundle/BundleCompare.jsx";
import { BatchReview } from "../review/BatchReview.jsx";
import { problem } from "../shared/i18n.js";
import { Star, Waiting } from "../shared/parts.jsx";
import { ByHand } from "./ByHand.jsx";
import { Opened } from "./Opened.jsx";

// Route object: `hand`, or <view>-<id> for the views this screen opens.
const OPENERS = { review: BatchReview, capitalisation: BatchReview, bundles: BatchReview, bundle: BundleCompare };
const WHOLE = ["bundles", "capitalisation"]; // the lists of the whole base

// Screen 5: the placement runs and the bundles to review, the capitalisation choices, and the documents
// to read by hand.
export function Reviews(props) {
  const { session, kb, route, navigate, t } = props;
  const cut = route.obj.indexOf("-");
  const [view, id] = [route.obj.slice(0, cut), route.obj.slice(cut + 1)];
  const View = cut > 0 && OPENERS[view];
  if (!View && route.obj !== "hand") return <ReviewList {...props} />;
  return (
    <Opened t={t} navigate={navigate} to={t("app.reviews")}>
      {View ? <View key={route.obj} transport={session.view(view, id, kb)} /> : <ByHand {...props} />}
    </Opened>
  );
}

function ReviewList({ session, kb, navigate, t }) {
  const [items, setItems] = useState(null);
  const [rows, setRows] = useState({}); // <view>-<id> -> its rows, once read: how many wait, and the bundles' names
  const [hand, setHand] = useState(null);
  useEffect(() => {
    let live = true;
    session.call("doc.by_hand", { kb }).then(
      (found) => live && setHand(found.total),
      () => {}, // as for the counts below
    );
    const read = (view, id) =>
      session.view(view, id, kb).load().then(
        ({ data }) => live && setRows((before) => ({ ...before, [`${view}-${id}`]: data.rows || [] })),
        () => {}, // the list stands without its counts; opening it says what is wrong
      );
    const kinds = ["placement.suggested", "bundle.upsert"];
    session.call("kb.log", { kb, kinds, limit: 50 }).then(
      async ({ events }) => {
        const seen = new Set();
        const found = [];
        for (const event of events) {
          const [view, id] =
            event.kind === "bundle.upsert" ? ["bundle", event.data.bundle_id] : ["review", event.data.run_id];
          if (!id || seen.has(`${view}-${id}`)) continue;
          seen.add(`${view}-${id}`);
          found.push({ view, id, at: event.at, counts: event.data.counts });
        }
        await Promise.all(found.filter((item) => item.view === "review").map((run) => read("review", run.id)));
        if (live) setItems(found);
      },
      (error) => live && setItems({ error: problem(error) }),
    );
    for (const view of WHOLE) read(view, "current");
    return () => {
      live = false;
    };
  }, [session, kb]);

  if (!items || items.error) return <Waiting message={items?.error} />;
  const line = ({ view, id }, title, about, waits) => (
    <li key={`${view}-${id}`}>
      <button type="button" class="open" onClick={() => navigate({ obj: id ? `${view}-${id}` : view })}>
        {waits && <Star />}
        <span class="what">
          <strong>{title}</strong>
          {about && <span class="muted">{about}</span>}
        </span>
      </button>
    </li>
  );
  const runs = items.filter((item) => item.view === "review");
  // a run is past once newer runs hold all its documents; the newest comes first
  const newer = new Set();
  const older = runs.filter((run) => {
    const own = (rows[`review-${run.id}`] || []).map((row) => row.doc_id);
    const past = own.length > 0 && own.every((id) => newer.has(id));
    for (const id of own) newer.add(id);
    return past;
  });
  // what a list is about, then how many of its rows wait for the user (unknown until they are read)
  const counted = (item, title, about) => {
    const open = rows[`${item.view}-${item.id}`]?.filter((row) => !row.decided && !row.sure).length;
    const wait = open !== undefined && t(open ? "app.to_decide" : "app.none_to_decide", { count: open });
    return line(item, title, [about, wait].filter(Boolean).join(" "), open > 0);
  };
  const runLine = (run) =>
    counted(
      run,
      t("app.review_placement", { at: run.at ? t.when(run.at) : "" }),
      run.counts && t("app.about_placement", { decided: run.counts.decided ?? 0, documents: run.counts.documents ?? 0 }),
    );
  const bundles = items.filter((item) => item.view === "bundle");
  const named = Object.fromEntries((rows["bundles-current"] || []).map((row) => [row.doc_id, row]));
  return (
    <>
      <h1>{t("app.reviews_title")}</h1>
      <p class="lead">{t("app.reviews_about")}</p>
      <ul class="rows" data-testid="reviews">
        {WHOLE.map((view) => counted({ view, id: "current" }, t(`app.review_${view}`), t(`app.about_${view}`)))}
        {line({ view: "hand" }, t("hand.title"), hand === null ? "" : t(hand ? "app.about_hand" : "hand.empty", { count: hand }), hand > 0)}
        {runs.filter((run) => !older.includes(run)).map(runLine)}
      </ul>
      {older.length > 0 && (
        <details class="fold" data-testid="older-runs">
          <summary>{t("app.older_runs", { count: older.length })}</summary>
          <ul class="rows">{older.map(runLine)}</ul>
        </details>
      )}
      {bundles.length > 0 && (
        <details class="fold" open={bundles.length <= 5}>
          <summary>{t("app.each_bundle", { count: bundles.length })}</summary>
          <ul class="rows">
            {bundles.map((item) => {
              const row = named[item.id];
              const others = row?.alternatives?.length;
              return line(item, row?.title || row?.path || t("app.review_bundle", { id: item.id }), others > 0 && t("app.bundle_others", { count: others }));
            })}
          </ul>
        </details>
      )}
    </>
  );
}
