"""Translated surface: server instructions and prompt texts (en / fr / de)."""

INSTRUCTIONS = {
    "en": (
        "telcontar keeps a local knowledge base about a folder of documents.\n"
        "Call order: kb_status first. Run kb_scan before any analysis, then poll job_status "
        "with the returned job_id. To change files: plan_create, plan_add_ops, plan_preview, "
        "then plan_apply.\n"
        "Invariants: nothing is ever deleted. Every file change goes through a plan. Undo "
        "belongs to the user. A declined approval leaves the plan pending; do not retry it "
        "unless the user asks.\n"
        "Ids: pass plan_id, job_id and confirm_token back exactly as received.\n"
        "Without resource support, use kb_status instead of tct://kb/status.\n"
        "Skills: tct-check describes the health check."
    ),
    "fr": (
        "telcontar tient une base de connaissances locale sur un dossier de documents.\n"
        "Ordre des appels : kb_status d'abord. Lancer kb_scan avant toute analyse, puis suivre "
        "job_status avec le job_id reçu. Pour modifier des fichiers : plan_create, "
        "plan_add_ops, plan_preview, puis plan_apply.\n"
        "Règles : rien n'est jamais supprimé. Toute modification passe par un plan. "
        "L'annulation appartient à l'utilisateur. Un refus laisse le plan en attente ; ne pas "
        "recommencer sans demande de l'utilisateur.\n"
        "Identifiants : renvoyer plan_id, job_id et confirm_token tels que reçus.\n"
        "Sans gestion des ressources, utiliser kb_status au lieu de tct://kb/status.\n"
        "Compétences : tct-check décrit le bilan de santé."
    ),
    "de": (
        "telcontar führt eine lokale Wissensbasis über einen Dokumentenordner.\n"
        "Reihenfolge: zuerst kb_status. Vor jeder Analyse kb_scan starten, dann job_status mit "
        "der erhaltenen job_id abfragen. Für Dateiänderungen: plan_create, plan_add_ops, "
        "plan_preview, dann plan_apply.\n"
        "Regeln: Nichts wird je gelöscht. Jede Änderung läuft über einen Plan. Rückgängig "
        "machen darf nur der Benutzer. Eine Ablehnung lässt den Plan offen; nicht ohne Bitte "
        "des Benutzers wiederholen.\n"
        "Kennungen: plan_id, job_id und confirm_token unverändert zurückgeben.\n"
        "Ohne Ressourcen-Unterstützung kb_status statt tct://kb/status verwenden.\n"
        "Skills: tct-check beschreibt den Gesundheitscheck."
    ),
}

PROMPT_CHECK = {
    "en": {
        "title": "Health check",
        "description": "Check the knowledge base for duplicates and pending work.",
        "body": "Run a health check of this knowledge base. Follow the skill tct-check.",
        "status": "Current status",
        "extra": "Additional instructions",
    },
    "fr": {
        "title": "Bilan de santé",
        "description": "Vérifier la base : doublons et travail en attente.",
        "body": "Fais le bilan de santé de cette base. Suis la compétence tct-check.",
        "status": "État actuel",
        "extra": "Consignes complémentaires",
    },
    "de": {
        "title": "Gesundheitscheck",
        "description": "Die Wissensbasis auf Duplikate und offene Arbeit prüfen.",
        "body": "Führe einen Gesundheitscheck dieser Wissensbasis durch. Nutze den Skill tct-check.",
        "status": "Aktueller Stand",
        "extra": "Zusätzliche Hinweise",
    },
}

APPROVAL_QUESTION = {
    "en": "Apply plan {plan_id}? {ops} operations, {deviations} deviation(s), {low} low confidence.",
    "fr": "Appliquer le plan {plan_id} ? {ops} opérations, {deviations} écart(s), {low} peu sûr(s).",
    "de": "Plan {plan_id} anwenden? {ops} Vorgänge, {deviations} Abweichung(en), {low} unsicher.",
}
