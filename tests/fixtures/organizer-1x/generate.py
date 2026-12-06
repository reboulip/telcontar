"""Generate the committed 1.x fixture (`sirh-S/`) by driving the 1.3 server tools, no LLM.

Run once, before Phase 31 deletes `server/`:

    uv run python tests/fixtures/organizer-1x/generate.py [output_dir]

It copies the `sirh-S` synthetic corpus to a temp folder named `Projet SIRH`, records the
documents from the corpus ground truth, quarantines clutter / exact-duplicate copies /
superseded versions, archives one version, adds events and memory notes, then writes
INDEX.md, manifest.json, SUMMARY.md. The absolute temp root is rewritten to a fixed
`/home/demo/Projet SIRH` and the result is copied to `output_dir` (default `sirh-S/` next to
this file). Output is not byte-deterministic (plan ids, timestamps): generate once, commit once.
"""

from __future__ import annotations

import collections
import gzip
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
# The script directory, not the repo root, is on sys.path under `uv run python script`.
sys.path.insert(0, str(REPO))

from server import egress, journal, registry, tools  # noqa: E402
from server.profile import load_profile  # noqa: E402

CORPUS = REPO / "tests" / "fixtures" / "corpora" / "sirh-S"
FIXED_ROOT = "/home/demo/Projet SIRH"
MAX_MENTIONED = 6  # keep the registry small: at most this many "mentioned" entities per document


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE / "sirh-S"
    assert not out.exists(), f"{out} exists: delete it first"
    gt_bytes = (CORPUS / "ground_truth.json.gz").read_bytes()
    gt = json.loads(gzip.decompress(gt_bytes))
    docs = {d["path"]: d for d in gt["documents"]}
    people = {p["id"]: p["name"] for p in gt["world"]["people"]}
    orgs = {o["id"]: o["name"] for o in gt["world"]["organisations"]}

    work = Path(tempfile.mkdtemp(prefix="tct-1x-fixture-"))
    root = work / "Projet SIRH"
    shutil.copytree(CORPUS / "tree", root)
    org = root / ".organizer"
    quarantine = root / "_quarantine"
    paths = {
        "plans": org / "plans",
        "journal": org / "journal.jsonl",
        "registry": org / "registry.json",
        "events": org / "events.jsonl",
        "graph": org / "graph.json",
        "archive": org / "archive.jsonl",
        "egress": org / "egress.jsonl",
        "memory": org / "memory.md",
    }
    profile = load_profile("is_it_project", REPO / "profiles")

    # --- selection ---------------------------------------------------------------------
    for p, d in docs.items():
        assert sha256(root / p) == d["content_id"].removeprefix("sha256:"), p
    exact_copies = {
        r["from"]
        for r in gt["relations"]
        if r["kind"] == "duplicate_of"
        and docs[r["from"]]["content_id"] == docs[r["to"]]["content_id"]
    }
    assert len(exact_copies) == 6, exact_copies
    # No document type is skipped (all 9 sirh types are in the 1.x profile); only unrecordable
    # documents (encrypted / corrupt / no text) stay in the tree unrecorded.
    to_record = {
        p: d
        for p, d in docs.items()
        if p not in exact_copies and d["expected_failure"] is None and d["has_text"]
    }
    skipped_unrecordable = len(docs) - len(exact_copies) - len(to_record)
    assert all(d["type"] in profile.document_type_ids() for d in to_record.values())
    superseded = [
        m["doc"]
        for b in gt["bundles"]
        for m in b["members"]
        if m["role"] == "superseded" and m["doc"] in to_record
    ]
    assert len(superseded) >= 3
    quarantined_versions, archived_version = superseded[:2], superseded[2]
    clutter = [c["path"] for c in gt["clutter"]]

    # --- record ------------------------------------------------------------------------
    def entities(d: dict) -> list[dict]:
        out: list[dict] = []
        seen: set[str] = set()
        mentioned = 0
        refs = [(a, "author") for a in d["authors"]] + [
            (m["entity"], "mentioned")
            for m in d["mentions"]
            if m["kind"] in ("person", "organisation")
        ]
        for eid, role in refs:
            if eid in seen or eid not in {**people, **orgs}:
                continue
            if role == "mentioned":
                if mentioned >= MAX_MENTIONED:
                    continue
                mentioned += 1
            seen.add(eid)
            out.append(
                {
                    "name": people.get(eid) or orgs[eid],
                    "role": role,
                    "kind": "person" if eid in people else "org",
                }
            )
        return out

    batch = [
        {
            "checksum": d["content_id"].removeprefix("sha256:"),
            "path": str(root / p),
            "title": d["title"],
            "type": d["type"],
            "summary": f"{d['title']} ({d['format']}, {d['language']}), catégorie {d['category']}.",
            "provenance": f"Déposé dans le dossier projet SIRH, catégorie {d['category']}.",
            "date": d["date"],
            "entities": entities(d),
        }
        for p, d in to_record.items()
    ]
    res = tools.record_document_batch(batch, paths["registry"], profile)
    assert not res["errors"], res["errors"]

    for ev in gt["world"]["events"]:
        tools.create_event(ev["label"], ev["date"], paths["events"])

    # --- plan A: clutter, exact-duplicate copies, 2 recorded superseded versions ---------
    # 1.x picks a quarantine destination when an op is proposed, so two same-name files in one
    # plan would collide at execution (second op fails). Split into plans with unique basenames,
    # proposing each plan only after the previous one ran (the next name is then collision-safe).
    # target_dir=None: no empty-folder sweep, so the committed tree keeps its folders.
    kw = {
        "registry_path": paths["registry"],
        "quarantine_dir": quarantine,
        "archive_path": paths["archive"],
        "target_dir": None,
        "memory_path": paths["memory"],
    }
    todo = clutter + sorted(exact_copies) + quarantined_versions
    n_plans = 0
    while todo:
        chunk: list[str] = []
        for p in list(todo):
            if Path(p).name not in {Path(c).name for c in chunk}:
                chunk.append(p)
                todo.remove(p)
        plan_a = tools.create_plan(paths["plans"])["plan_id"]
        for p in chunk:
            reason = (
                "clutter"
                if p in clutter
                else "exact duplicate"
                if p in exact_copies
                else "superseded version"
            )
            tools.propose_quarantine(str(root / p), plan_a, paths["plans"], quarantine, reason)
        tools.approve_plan(plan_a, paths["plans"])
        done = tools.execute_plan(plan_a, paths["plans"], paths["journal"], **kw)
        assert done["ops_failed"] == 0 and done["state"] == "done", done
        n_plans += 1

    # --- plan B: 1 archived version + 2 memory notes -----------------------------------
    plan_b = tools.create_plan(paths["plans"])["plan_id"]
    arch_sum = docs[archived_version]["content_id"].removeprefix("sha256:")
    tools.propose_archive_document(
        arch_sum,
        "superseded version withdrawn",
        plan_b,
        paths["plans"],
        paths["registry"],
        quarantine,
    )
    notes = [
        "Le dossier regroupe les documents du programme SIRH ; les versions v1 à v3 sont "
        "remplacées par la version finale.",
        "Les fichiers système (Thumbs.db, .DS_Store, desktop.ini) et les fichiers verrou ~$ "
        "sont du bruit à mettre en quarantaine.",
    ]
    for n in notes:
        r = tools.propose_memory_note(n, plan_b, paths["plans"], paths["memory"], 4000)
        assert not r.get("skipped"), r
    tools.approve_plan(plan_b, paths["plans"])
    done = tools.execute_plan(plan_b, paths["plans"], paths["journal"], **kw)
    assert done["ops_failed"] == 0 and done["state"] == "done", done

    # --- graph, index, summary, egress -------------------------------------------------
    tools.build_graph(paths["registry"], paths["events"], paths["graph"])
    tools.write_index(str(root), paths["journal"])
    tools.write_summary(
        str(root),
        "# Synthèse du projet\n\nCorpus synthétique SIRH (fixture 1.x). "
        f"{len(to_record)} documents analysés, {len(exact_copies)} copies exactes et "
        f"{len(clutter)} fichiers parasites mis en quarantaine.\n",
    )
    for p in list(to_record)[:3]:
        entry = egress.EgressEntry.new(str(root / p), to_record[p]["size_bytes"], "extract_text")
        egress.append(paths["egress"], entry)

    # --- rewrite the temp root in every text file the run wrote --------------------------
    tmp_root = str(root)
    written = [*org.rglob("*"), root / "INDEX.md", root / "manifest.json", root / "SUMMARY.md"]
    for f in written:
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8")
        if tmp_root in text:
            f.write_text(text.replace(tmp_root, FIXED_ROOT), encoding="utf-8", newline="")
    assert not any(tmp_root in q.name for q in quarantine.rglob("*"))
    assert not any(tmp_root in f.read_text(encoding="utf-8") for f in written if f.is_file()), (
        "temp root left in a text file"
    )

    # --- self-checks -------------------------------------------------------------------
    def rebase(p: str) -> Path:
        assert p.startswith(FIXED_ROOT + "/"), p
        return root / p.removeprefix(FIXED_ROOT + "/")

    reg = registry.load(paths["registry"])
    status = collections.Counter(r.status for r in reg.documents.values())
    assert len(reg.documents) == len(to_record), (len(reg.documents), len(to_record))
    assert status == {"active": len(to_record) - 3, "quarantined": 2, "archived": 1}, status
    for r in reg.documents.values():
        assert sha256(rebase(r.path)) == r.checksum, r.path
        assert (r.status == "active") == ("_quarantine" not in r.path), r.path
    jr = journal.all_entries(paths["journal"])
    quar = [e for e in jr if e["op_type"] == "quarantine"]
    # +1: archive_document self-journals as op_type "quarantine"
    assert len(quar) == len(clutter) + len(exact_copies) + 2 + 1, len(quar)
    assert all(rebase(e["dst"]).is_file() for e in quar)
    assert sum(e["op_type"] == "memory_note" for e in jr) == 2
    mem = paths["memory"].read_text(encoding="utf-8")
    assert all(n in mem for n in notes)
    assert len(paths["archive"].read_text(encoding="utf-8").splitlines()) == 1
    event_lines = paths["events"].read_text(encoding="utf-8").splitlines()
    assert len([ln for ln in event_lines if ln]) == len(gt["world"]["events"])
    assert len(list(paths["plans"].glob("*.json"))) == n_plans + 1
    assert len(list(quarantine.iterdir())) == len(clutter) + len(exact_copies) + 2 + 1

    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(root, out)
    shutil.rmtree(work)
    print(
        f"{out}: recorded={len(to_record)} {dict(status)} quarantine_ops={len(quar)} plans={n_plans + 1} "
        f"events={len(gt['world']['events'])} memory_notes=2 "
        f"skipped_unrecordable={skipped_unrecordable} exact_copies_unrecorded={len(exact_copies)}"
    )
    print(f"ground_truth sha256={hashlib.sha256(gt_bytes).hexdigest()}")


if __name__ == "__main__":
    main()
