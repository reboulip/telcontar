import { folderOf } from "../shared/parts.jsx";

export const ASIDE = ["trash", "quarantine", "archive"];

// The plan as a person reads it: one group per place, with the documents it receives. What leaves
// the folders (trash, set aside, archive) comes first: it is what deserves a look.
// `folders` are the other places a document can be sent to.
export function targetsOf(changes, intents, folders) {
  const groups = new Map();
  const group = (kind, folder = "") => {
    const key = kind === "folder" ? folder : `:${kind}`;
    if (!groups.has(key)) groups.set(key, { key, kind, folder, rows: [], made: false, intent: null });
    return groups.get(key);
  };
  const runs = ({ outcome }) => ["ok", "suffixed"].includes(outcome);
  const rowOf = new Map(); // a document filed, labelled and renamed is one row, for its operations
  for (const change of changes) {
    if (change.op === "mkdir") {
      if (change.to && change.outcome !== "skipped") Object.assign(group("folder", change.to), { made: change.seq });
      continue;
    }
    const known = change.doc_id && rowOf.get(change.doc_id);
    if (change.op === "set_category" && known) {
      known.seqs.push(change.seq);
      continue;
    }
    if (change.op === "rename" && known && change.to && runs(known) && runs(change)) {
      known.seqs.push(change.seq);
      known.to = change.to;
      known.renamed = true;
      continue;
    }
    const row = { ...change, seqs: [change.seq] };
    if (change.doc_id) rowOf.set(change.doc_id, row);
    if (change.outcome === "failed") group("failed").rows.push(row);
    else if (change.outcome === "skipped") group("unchanged").rows.push(row);
    else if (ASIDE.includes(change.op)) group(change.op).rows.push(row);
    else group("folder", folderOf(change.to || change.from || "")).rows.push(row);
  }
  for (const folder of folders) group("folder", folder);
  for (const intent of intents) if (groups.has(intent.folder)) groups.get(intent.folder).intent = intent;
  const rank = ({ kind }) => ["failed", ...ASIDE, "folder", "unchanged"].indexOf(kind);
  return [...groups.values()].sort(
    (a, b) => rank(a) - rank(b) || Number(!a.rows.length) - Number(!b.rows.length) || a.folder.localeCompare(b.folder),
  );
}
