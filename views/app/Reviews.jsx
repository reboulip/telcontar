import { useEffect, useState } from "preact/hooks";
import { BundleCompare } from "../bundle/BundleCompare.jsx";
import { BatchReview } from "../review/BatchReview.jsx";
import { Opened } from "./Opened.jsx";

// Route object: <view>-<id>, for the views this screen opens.
const OPENERS = { review: BatchReview, capitalisation: BatchReview, bundles: BatchReview, bundle: BundleCompare };

// Screen 5: the placement runs and the bundles to review, and the capitalisation choices.
export function Reviews(props) {
  const { session, kb, route, navigate, t } = props;
  const cut = route.obj.indexOf("-");
  const [view, id] = [route.obj.slice(0, cut), route.obj.slice(cut + 1)];
  const View = cut > 0 && OPENERS[view];
  if (!View) return <ReviewList {...props} />;
  return (
    <Opened t={t} navigate={navigate}>
      <View key={route.obj} transport={session.view(view, id, kb)} />
    </Opened>
  );
}

function ReviewList({ session, kb, navigate, t }) {
  const [items, setItems] = useState(null);
  useEffect(() => {
    let live = true;
    const kinds = ["placement.suggested", "bundle.upsert"];
    session.call("kb.log", { kb, kinds, limit: 50 }).then(
      ({ events }) => {
        const seen = new Set();
        const found = [];
        for (const event of events) {
          const [view, id] =
            event.kind === "bundle.upsert" ? ["bundle", event.data.bundle_id] : ["review", event.data.run_id];
          if (!id || seen.has(`${view}-${id}`)) continue;
          seen.add(`${view}-${id}`);
          found.push({ view, id });
        }
        found.push({ view: "capitalisation", id: "current" }, { view: "bundles", id: "current" });
        if (live) setItems(found);
      },
      (error) => live && setItems({ error }),
    );
    return () => {
      live = false;
    };
  }, [session, kb]);

  if (!items) return <p>{t("app.loading")}</p>;
  if (items.error) return <p role="alert">{`${items.error.code}: ${items.error.message}`}</p>;
  const label = ({ view, id }) =>
    view === "capitalisation" || view === "bundles"
      ? t(view === "bundles" ? "app.review_bundles" : "app.review_capitalisation")
      : t(view === "bundle" ? "app.review_bundle" : "app.review_placement", { id });
  return (
    <ul class="app-list" data-testid="reviews">
      {items.map((item) => (
        <li key={`${item.view}-${item.id}`}>
          <button type="button" onClick={() => navigate({ obj: `${item.view}-${item.id}` })}>
            {label(item)}
          </button>
        </li>
      ))}
    </ul>
  );
}
