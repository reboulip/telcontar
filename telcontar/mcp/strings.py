"""Server instructions (INT-05), always sent, in en / fr / de. Budget: under 400 tokens each.

The text names only tools that exist. A later phase adds a line for each journey it ships
(plans, analysis) in the same edit that adds the tools.
"""

INSTRUCTIONS = {
    "en": (
        "telcontar keeps a local knowledge base about a folder of documents.\n"
        "Call order: kb_status first. Run kb_scan before an analysis, not before a question, then poll job_status "
        "with the returned job_id.\n"
        "Invariants: nothing is ever deleted. Every file change goes through a plan. Undo "
        "belongs to the user.\n"
        "Plans: plan_create, plan_add_ops, plan_preview (changes and checks), then plan_apply once the user approved.\n"
        "Writes: doc_set_metadata always with source, confidence and evidence; you may exclude or quarantine with doc_set_state; the user decides the rest. Durable instructions: note_save kind memory.\n"
        "Ids: pass kb and job_id back exactly as received. Lists are paginated: pass the "
        "returned cursor back.\n"
        "Analysis: use the tct-analyse-document skill (analyze, doc_text, doc_set_metadata).\n"
        "Graph: graph_query (read-only), graph_upsert, ku_upsert.\n"
        "Discover: skill tct-discover (discovery_sample). Questions: skill tct-dialogue, cite sources.\n"
        "Errors carry a stable code and a hint: read the hint before retrying.\n"
        "Without resource support, use kb_status instead of tct://kb/status."
    ),
    "fr": (
        "telcontar tient une base de connaissances locale sur un dossier de documents.\n"
        "Ordre des appels : kb_status d'abord. Lancer kb_scan avant une analyse, pas avant une question, puis suivre "
        "job_status avec le job_id reçu.\n"
        "Règles : rien n'est jamais supprimé. Toute modification de fichier passe par un plan. "
        "L'annulation appartient à l'utilisateur.\n"
        "Plans : plan_create, plan_add_ops, plan_preview (changements et contrôles), puis plan_apply après l'accord de l'utilisateur.\n"
        "Écritures : doc_set_metadata toujours avec source, confiance et preuve ; vous pouvez exclure ou mettre en quarantaine avec doc_set_state ; l'utilisateur décide du reste. Consignes durables : note_save kind memory.\n"
        "Identifiants : renvoyer kb et job_id tels que reçus. Les listes sont paginées : "
        "renvoyer le curseur reçu.\n"
        "Analyse : suivre le skill tct-analyse-document (analyze, doc_text, doc_set_metadata).\n"
        "Graphe : graph_query (lecture seule), graph_upsert, ku_upsert.\n"
        "Découvrir : skill tct-discover (discovery_sample). Questions : skill tct-dialogue, sources citées.\n"
        "Les erreurs portent un code stable et une piste : lire la piste avant de réessayer.\n"
        "Sans gestion des ressources, utiliser kb_status au lieu de tct://kb/status."
    ),
    "de": (
        "telcontar führt eine lokale Wissensbasis über einen Dokumentenordner.\n"
        "Reihenfolge: zuerst kb_status. Vor einer Analyse (nicht vor einer Frage) kb_scan starten, dann job_status mit "
        "der erhaltenen job_id abfragen.\n"
        "Regeln: Nichts wird je gelöscht. Jede Dateiänderung läuft über einen Plan. Rückgängig "
        "machen darf nur der Benutzer.\n"
        "Pläne: plan_create, plan_add_ops, plan_preview (Änderungen und Prüfungen), dann plan_apply nach der Freigabe des Benutzers.\n"
        "Schreiben: doc_set_metadata immer mit Quelle, Konfidenz und Beleg; ausschließen oder in Quarantäne setzen darf man mit doc_set_state; den Rest entscheidet der Benutzer. Dauerhafte Hinweise: note_save kind memory.\n"
        "Kennungen: kb und job_id unverändert zurückgeben. Listen sind seitenweise: den "
        "erhaltenen Cursor zurückgeben.\n"
        "Analyse: das Skill tct-analyse-document nutzen (analyze, doc_text, doc_set_metadata).\n"
        "Graph: graph_query (nur lesen), graph_upsert, ku_upsert.\n"
        "Erkunden: Skill tct-discover (discovery_sample). Fragen: Skill tct-dialogue, Quellen nennen.\n"
        "Fehler tragen einen stabilen Code und einen Hinweis: den Hinweis vor einem neuen "
        "Versuch lesen.\n"
        "Ohne Ressourcen-Unterstützung kb_status statt tct://kb/status verwenden."
    ),
}

APPROVAL_QUESTION = {
    "en": "Apply plan {plan_id} (revision {revision})?\nThis plan will: {principles}.\n"
    "Operations: {ops}. Errors: {errors}, warnings: {warnings}{codes}.\n{reason}\n"
    "No file is erased. You can undo the plan afterwards.",
    "fr": "Appliquer le plan {plan_id} (révision {revision}) ?\nCe plan va : {principles}.\n"
    "Opérations : {ops}. Erreurs : {errors}, avertissements : {warnings}{codes}.\n{reason}\n"
    "Aucun fichier n'est effacé. Vous pourrez annuler le plan ensuite.",
    "de": "Plan {plan_id} (Revision {revision}) anwenden?\nDieser Plan wird: {principles}.\n"
    "Operationen: {ops}. Fehler: {errors}, Warnungen: {warnings}{codes}.\n{reason}\n"
    "Keine Datei wird gelöscht. Sie können den Plan danach rückgängig machen.",
}
"""The approval form. The first lines are facts of the server (plan id, counts, one fixed sentence
per kind of operation). The one line of model text is `REASON_LINE`, cut and cleaned by the facade;
it never holds a path, a quote or text of a document."""

PRINCIPLES = {
    "en": {
        "move": "move files to other folders",
        "rename": "rename files",
        "mkdir": "create folders",
        "trash": "send files to the trash folder",
        "quarantine": "move files to the quarantine folder",
        "archive": "move files to an archive",
        "write_file": "write new files (never over an existing one)",
        "set_category": "change the category of documents",
    },
    "fr": {
        "move": "déplacer des fichiers vers d'autres dossiers",
        "rename": "renommer des fichiers",
        "mkdir": "créer des dossiers",
        "trash": "envoyer des fichiers à la corbeille",
        "quarantine": "déplacer des fichiers en quarantaine",
        "archive": "déplacer des fichiers vers une archive",
        "write_file": "écrire de nouveaux fichiers (jamais sur un fichier existant)",
        "set_category": "changer la catégorie de documents",
    },
    "de": {
        "move": "Dateien in andere Ordner verschieben",
        "rename": "Dateien umbenennen",
        "mkdir": "Ordner anlegen",
        "trash": "Dateien in den Papierkorb legen",
        "quarantine": "Dateien in die Quarantäne verschieben",
        "archive": "Dateien in ein Archiv verschieben",
        "write_file": "neue Dateien schreiben (nie über eine vorhandene)",
        "set_category": "die Kategorie von Dokumenten ändern",
    },
}

REASON_LINE = {
    "en": "Reason given by the assistant: {reason}",
    "fr": "Raison donnée par l'assistant : {reason}",
    "de": "Vom Assistenten genannter Grund: {reason}",
}
NO_REASON = {"en": "(none given)", "fr": "(aucune)", "de": "(keiner)"}

STATE_QUESTION = {
    "en": "Mark document {doc} as {state}? This raises trust: only you can allow it.\n{reason}",
    "fr": "Marquer le document {doc} comme {state} ? Cela renforce la confiance : vous seul pouvez l'autoriser.\n{reason}",
    "de": "Dokument {doc} als {state} markieren? Das erhöht das Vertrauen: nur Sie dürfen das erlauben.\n{reason}",
}
METADATA_QUESTION = {
    "en": "Record these values on document {doc} as written by you (human)? {values}\n{reason}",
    "fr": "Enregistrer ces valeurs sur le document {doc} comme écrites par vous (humain) ? {values}\n{reason}",
    "de": "Diese Werte für Dokument {doc} als von Ihnen verfasst (human) speichern? {values}\n{reason}",
}

GRAPH_QUESTION = {
    "en": "Record these items in the knowledge graph as validated, rejected or written by you? {items}\n{reason}",
    "fr": "Enregistrer ces éléments dans le graphe de connaissances comme validés, rejetés ou écrits par vous ? {items}\n{reason}",
    "de": "Diese Einträge im Wissensgraphen als bestätigt, abgelehnt oder von Ihnen verfasst speichern? {items}\n{reason}",
}

BUNDLE_ENDS = {
    "en": "no longer recorded: {link}",
    "fr": "ne sera plus enregistré : {link}",
    "de": "wird nicht mehr geführt: {link}",
}

BUNDLE_QUESTION = {
    "en": "Record this bundle as {status}? {subject}: {items}\n{reason}",
    "fr": "Enregistrer ce lot comme {status} ? {subject} : {items}\n{reason}",
    "de": "Dieses Bündel als {status} speichern? {subject}: {items}\n{reason}",
}
BUNDLE_STATUS = {
    "en": {"proposed": "written by you", "validated": "validated", "rejected": "rejected"},
    "fr": {"proposed": "écrit par vous", "validated": "validé", "rejected": "rejeté"},
    "de": {"proposed": "von Ihnen verfasst", "validated": "bestätigt", "rejected": "abgelehnt"},
}

ARBITRATION_QUESTION = {
    "en": "Settle this contradiction? A: {a} B: {b} Decision: {decision}.\n{reason}",
    "fr": "Trancher cette contradiction ? A : {a} B : {b} Décision : {decision}.\n{reason}",
    "de": "Diesen Widerspruch entscheiden? A: {a} B: {b} Entscheidung: {decision}.\n{reason}",
}
BOTH_VALID = {"en": "both stay", "fr": "les deux restent", "de": "beide bleiben"}
STAYS = {"en": "{side} stays", "fr": "{side} reste", "de": "{side} bleibt"}

TAXONOMY_QUESTION = {
    "en": "Validate this taxonomy? {count} categories: {names}\n{reason}",
    "fr": "Valider ce plan de classement ? {count} catégories : {names}\n{reason}",
    "de": "Diesen Ablageplan bestätigen? {count} Kategorien: {names}\n{reason}",
}

POLICY_QUESTION = {
    "en": "Approve this policy? Plans that follow it in every operation will run without asking "
    "you.\nFolder plan: version {taxonomy}. Placement confidence at least {confidence}.\n"
    "Renames: {naming} (at most {length} characters, confidence at least {rename}). "
    "Automatic trash: {trash}. Automatic set-aside: {quarantine}. Archive: {archive}.\n"
    "Share to check by hand: {sample} %.\n{reason}",
    "fr": "Approuver cette politique ? Les plans qui la suivent pour chaque opération "
    "s'exécuteront sans vous demander.\nPlan de classement : version {taxonomy}. Confiance de "
    "classement d'au moins {confidence}.\nRenommages : {naming} (au plus {length} caractères, "
    "confiance d'au moins {rename}). Mise à la corbeille automatique : {trash}. Mise à l'écart "
    "automatique : {quarantine}. Archivage : {archive}.\nPart à vérifier à la "
    "main : {sample} %.\n{reason}",
    "de": "Diese Richtlinie genehmigen? Pläne, die ihr in jedem Vorgang folgen, laufen ohne "
    "Rückfrage.\nAblageplan: Version {taxonomy}. Zuordnungssicherheit mindestens {confidence}."
    "\nUmbenennen: {naming} (höchstens {length} Zeichen, Sicherheit mindestens {rename}). "
    "Automatisch in den Papierkorb: {trash}. Automatisch zurückstellen: {quarantine}. "
    "Archivieren: {archive}.\nVon Hand zu prüfender Anteil: {sample} %.\n{reason}",
}
POLICY_CRITERIA = {
    "en": {
        "exact_duplicate_non_canonical": "extra copies of identical files",
        "empty_file": "empty files",
        "temp_office_file": "temporary Office files",
        "system_file": "system files",
        "failed_extraction": "files that cannot be read",
        "conflicting_type": "files of a conflicting type",
        "superseded_after_capitalisation": "superseded documents",
        "none": "none",
    },
    "fr": {
        "exact_duplicate_non_canonical": "copies en trop de fichiers identiques",
        "empty_file": "fichiers vides",
        "temp_office_file": "fichiers temporaires Office",
        "system_file": "fichiers système",
        "failed_extraction": "fichiers illisibles",
        "conflicting_type": "fichiers au type contradictoire",
        "superseded_after_capitalisation": "documents remplacés",
        "none": "aucun",
    },
    "de": {
        "exact_duplicate_non_canonical": "überzählige Kopien identischer Dateien",
        "empty_file": "leere Dateien",
        "temp_office_file": "temporäre Office-Dateien",
        "system_file": "Systemdateien",
        "failed_extraction": "nicht lesbare Dateien",
        "conflicting_type": "Dateien mit widersprüchlichem Typ",
        "superseded_after_capitalisation": "ersetzte Dokumente",
        "none": "keine",
    },
}

CONFIRM_QUESTION = {
    "en": "Confirm these items as written by you (human)? {items}\n{reason}",
    "fr": "Confirmer ces éléments comme écrits par vous (humain) ? {items}\n{reason}",
    "de": "Diese Einträge als von Ihnen verfasst (human) bestätigen? {items}\n{reason}",
}
