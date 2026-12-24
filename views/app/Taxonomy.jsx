import { TaxonomyEditor } from "../taxonomy/TaxonomyEditor.jsx";

// The taxonomy of the base: the view follows its newest version.
export function Taxonomy({ session, kb, navigate, t }) {
  const start = (
    <button type="button" class="main" data-testid="start" onClick={() => navigate({ screen: "dialogue", obj: "taxonomy" })}>
      {t("dialogue.journey_taxonomy")}
    </button>
  );
  return <TaxonomyEditor key={kb} transport={session.view("taxonomy", "current", kb)} start={start} />;
}
