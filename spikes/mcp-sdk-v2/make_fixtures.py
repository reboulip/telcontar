"""Regenerate fixtures/plan.json and fixtures/status.json (synthetic French SIRH names)."""

import json
from pathlib import Path

import planlib

HERE = Path(__file__).parent
DEEP = (
    "03 - Reprise des données/Comptes rendus/Ateliers de reprise des données historiques "
    "de paie et de gestion des temps/Versions intermédiaires soumises à la relecture du "
    "comité de pilotage"
)
LONG = (
    "Vrac/Compte rendu détaillé de l'atelier de rapprochement des cumuls annuels de paie, "
    "des compteurs de congés et des soldes de RTT - version de travail.docx"
)


def op(number: int, kind: str, path: str, confidence: float, reason: str, **extra: str) -> dict:
    entry = {"op_id": f"op-{number}", "op": kind, "doc_id": f"doc-{number:03d}", "path": path}
    entry |= extra
    conformance = extra.pop("conformance", None)
    if conformance is None:
        low = confidence < planlib.THRESHOLDS.get(kind, 0.0)
        conformance = "below_threshold" if low else "conforms"
    return entry | {"conformance": conformance, "confidence": confidence, "reason": reason}


OPS = [
    op(
        1,
        "move",
        "Vrac/CCTP_SIRH_v3.docx",
        0.96,
        "Cahier des charges",
        dest_dir="01 - Cadrage/Cahier des charges",
    ),
    op(
        2,
        "rename",
        "Vrac/CR copil (3).docx",
        0.91,
        "Convention de nommage",
        new_name="2026-03-12_compte-rendu_Comité de pilotage.docx",
    ),
    op(
        3,
        "move",
        "A trier/Planning reprise.xlsx",
        0.62,
        "Classement incertain",
        dest_dir="03 - Reprise des données",
    ),
    op(4, "trash", "Vrac/CCTP_SIRH_v3 - Copie.docx", 1.0, "Doublon exact non canonique"),
    op(5, "move", LONG, 0.88, "Compte rendu d'atelier", dest_dir=DEEP),
    op(
        6,
        "rename",
        "Contrats/avenant2.pdf",
        0.83,
        "Nom proposé hors convention",
        new_name="Avenant n°2 signé.pdf",
        conformance="deviation:naming.pattern",
    ),
]
UNTOUCHED = [
    "01 - Cadrage/Note de cadrage SIRH.docx",
    "Contrats/Marché notifié.pdf",
    "Vrac/Support formation paie.pptx",
]


def main() -> None:
    files = sorted(UNTOUCHED + [o["path"] for o in OPS])
    plan = {
        "plan_id": "plan-sirh-001",
        "kb": "sirh",
        "state": "draft",
        "approval_mode": "always",
        "confirm_token": "fixture-confirm-token",
    }
    plan |= planlib.derive("sirh", files, OPS, ["doc-005"])
    status = {
        "kb": "sirh",
        "root": "/synthetic/sirh",
        "profile": "is_it_project",
        "lang": "fr",
        "documents": {"total": 9, "new": 3, "modified": 1, "moved": 0, "missing": 0},
        "folders": ["01 - Cadrage", "A trier", "Contrats", "Vrac"],
        "jobs_running": 0,
        "plans_pending": 1,
        "last_scan": None,
    }
    (HERE / "fixtures").mkdir(exist_ok=True)
    for name, data in (("plan", plan), ("status", status)):
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        (HERE / "fixtures" / f"{name}.json").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
