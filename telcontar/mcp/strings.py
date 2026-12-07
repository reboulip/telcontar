"""Server instructions (INT-05), always sent, in en / fr / de. Budget: under 400 tokens each.

The text names only tools that exist. A later phase adds a line for each journey it ships
(plans, analysis) in the same edit that adds the tools.
"""

INSTRUCTIONS = {
    "en": (
        "telcontar keeps a local knowledge base about a folder of documents.\n"
        "Call order: kb_status first. Run kb_scan before any analysis, then poll job_status "
        "with the returned job_id.\n"
        "Invariants: nothing is ever deleted. Every file change goes through a plan. Undo "
        "belongs to the user.\n"
        "Plans: plan_create, plan_add_ops, plan_preview (changes and checks), then plan_apply once the user approved.\n"
        "Ids: pass kb and job_id back exactly as received. Lists are paginated: pass the "
        "returned cursor back.\n"
        "Errors carry a stable code and a hint: read the hint before retrying.\n"
        "Without resource support, use kb_status instead of tct://kb/status."
    ),
    "fr": (
        "telcontar tient une base de connaissances locale sur un dossier de documents.\n"
        "Ordre des appels : kb_status d'abord. Lancer kb_scan avant toute analyse, puis suivre "
        "job_status avec le job_id reçu.\n"
        "Règles : rien n'est jamais supprimé. Toute modification de fichier passe par un plan. "
        "L'annulation appartient à l'utilisateur.\n"
        "Plans : plan_create, plan_add_ops, plan_preview (changements et contrôles), puis plan_apply après l'accord de l'utilisateur.\n"
        "Identifiants : renvoyer kb et job_id tels que reçus. Les listes sont paginées : "
        "renvoyer le curseur reçu.\n"
        "Les erreurs portent un code stable et une piste : lire la piste avant de réessayer.\n"
        "Sans gestion des ressources, utiliser kb_status au lieu de tct://kb/status."
    ),
    "de": (
        "telcontar führt eine lokale Wissensbasis über einen Dokumentenordner.\n"
        "Reihenfolge: zuerst kb_status. Vor jeder Analyse kb_scan starten, dann job_status mit "
        "der erhaltenen job_id abfragen.\n"
        "Regeln: Nichts wird je gelöscht. Jede Dateiänderung läuft über einen Plan. Rückgängig "
        "machen darf nur der Benutzer.\n"
        "Pläne: plan_create, plan_add_ops, plan_preview (Änderungen und Prüfungen), dann plan_apply nach der Freigabe des Benutzers.\n"
        "Kennungen: kb und job_id unverändert zurückgeben. Listen sind seitenweise: den "
        "erhaltenen Cursor zurückgeben.\n"
        "Fehler tragen einen stabilen Code und einen Hinweis: den Hinweis vor einem neuen "
        "Versuch lesen.\n"
        "Ohne Ressourcen-Unterstützung kb_status statt tct://kb/status verwenden."
    ),
}

APPROVAL_QUESTION = {
    "en": "Apply plan {plan_id} (revision {revision})? {ops}. Errors: {errors}, warnings: {warnings}.",
    "fr": "Appliquer le plan {plan_id} (révision {revision}) ? {ops}. Erreurs : {errors}, avertissements : {warnings}.",
    "de": "Plan {plan_id} (Revision {revision}) anwenden? {ops}. Fehler: {errors}, Warnungen: {warnings}.",
}
"""The approval form. Built only from the plan id and counts, never from text a model wrote."""
