import { TaxonomyEditor } from "../taxonomy/TaxonomyEditor.jsx";

// The taxonomy of the base: the view follows its newest version.
export function Taxonomy({ session, kb }) {
  return <TaxonomyEditor key={kb} transport={session.view("taxonomy", "current", kb)} />;
}
