"""The eight prompts of the MCP surface (ADR-29), in English, French and German.

The ids are English and the same in every language; title, description and text are translated,
and the language is chosen when the server starts. Only the prompts of shipped journeys are
registered (``ENABLED``): ``check`` (the duplicate-cleanup slice of the health check), ``discover``,
``ask``, ``taxonomy``, ``ventilate``, ``bundles``, ``capitalise`` and
``profile``. The others are written down, tested, and
switched on by the phase that ships their skill.
"""

from __future__ import annotations

from typing import NamedTuple

from telcontar.core.safety.delimiter import UNTRUSTED_END


class PromptText(NamedTuple):
    title: str
    description: str


class PromptDef(NamedTuple):
    skill: str
    text: dict[str, PromptText]


PROMPTS: dict[str, PromptDef] = {
    "discover": PromptDef(
        "tct-discover",
        {
            "en": PromptText(
                "Discover the knowledge base",
                "Explore what the base holds and how it is organised.",
            ),
            "fr": PromptText(
                "Découvrir la base",
                "Explorer ce que contient la base et comment elle est organisée.",
            ),
            "de": PromptText(
                "Wissensbasis erkunden", "Erkunden, was die Basis enthält und wie sie geordnet ist."
            ),
        },
    ),
    "ask": PromptDef(
        "tct-dialogue",
        {
            "en": PromptText(
                "Ask the knowledge base", "Answer a question from the documents, with sources."
            ),
            "fr": PromptText(
                "Interroger la base",
                "Répondre à une question à partir des documents, avec les sources.",
            ),
            "de": PromptText(
                "Wissensbasis befragen", "Eine Frage aus den Dokumenten beantworten, mit Quellen."
            ),
        },
    ),
    "taxonomy": PromptDef(
        "tct-taxonomy",
        {
            "en": PromptText(
                "Build a classification plan", "Propose a folder plan that fits the documents."
            ),
            "fr": PromptText(
                "Construire un plan de classement",
                "Proposer un plan de dossiers adapté aux documents.",
            ),
            "de": PromptText(
                "Ablageplan erstellen", "Einen zu den Dokumenten passenden Ordnerplan vorschlagen."
            ),
        },
    ),
    "ventilate": PromptDef(
        "tct-ventilate",
        {
            "en": PromptText(
                "File new documents", "Place the new files in the classification plan."
            ),
            "fr": PromptText(
                "Ventiler les nouveaux fichiers",
                "Placer les nouveaux fichiers dans le plan de classement.",
            ),
            "de": PromptText(
                "Neue Dateien einordnen", "Die neuen Dateien in den Ablageplan einordnen."
            ),
        },
    ),
    "bundles": PromptDef(
        "tct-bundles",
        {
            "en": PromptText(
                "Group related documents", "Gather the documents that belong together."
            ),
            "fr": PromptText(
                "Constituer des bundles", "Rassembler les documents qui vont ensemble."
            ),
            "de": PromptText("Dokumente bündeln", "Zusammengehörige Dokumente zusammenführen."),
        },
    ),
    "profile": PromptDef(
        "tct-profile",
        {
            "en": PromptText(
                "Prepare a profile", "Propose the document types and fields that fit the base."
            ),
            "fr": PromptText(
                "Préparer un profil",
                "Proposer les types de documents et les champs adaptés à la base.",
            ),
            "de": PromptText(
                "Ein Profil vorbereiten",
                "Dokumenttypen und Felder vorschlagen, die zur Basis passen.",
            ),
        },
    ),
    "capitalise": PromptDef(
        "tct-capitalise",
        {
            "en": PromptText(
                "Capitalise knowledge", "Keep what the documents teach, and what can be set aside."
            ),
            "fr": PromptText(
                "Capitaliser", "Garder ce que les documents enseignent, et ce qui peut être écarté."
            ),
            "de": PromptText(
                "Wissen sichern", "Festhalten, was die Dokumente lehren, und was beiseite kann."
            ),
        },
    ),
    "check": PromptDef(
        "tct-check",
        {
            "en": PromptText("Health check", "Say what needs care in the base, and what to do."),
            "fr": PromptText(
                "Bilan de santé", "Dire ce qui demande de l'attention dans la base, et que faire."
            ),
            "de": PromptText(
                "Gesundheitscheck",
                "Sagen, was in der Basis Pflege braucht, und was zu tun ist.",
            ),
        },
    ),
}

ENABLED = frozenset(
    {"check", "discover", "ask", "taxonomy", "ventilate", "bundles", "profile", "capitalise"}
)

CHECK = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. Call kb_status. If files are new or changed, run kb_scan and wait with job_status.\n"
        "2. Call kb_read with the view check: each finding has a status, a count, examples and the "
        "journey that deals with it. Say what was not checked and why.\n"
        "3. Summarise in a few lines, most useful first, and ask the user what to deal with.\n"
        "4. For exact duplicates: kb_duplicates, then plan_create (a title and a rationale), one "
        "trash operation per non-canonical copy with plan_add_ops (reason "
        "exact_duplicate_non_canonical; at most 10000 per plan), plan_preview, then plan_apply: "
        "the user approves it. Never say a file was removed: it goes to the trash and the user "
        "can undo it.\n"
        "5. For names: propose one convention with policy_propose, `naming` only (a pattern such as "
        "{{date:%Y-%m-%d}} {{type}} {{title}}, from fields the documents have). The user sees "
        "examples and approves or corrects it; the renames then run at once. Say how many, which "
        "names are left and why, the least sure ones, and that tct undo puts the old names back."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. Appeler kb_status. S'il y a des fichiers nouveaux ou modifiés, lancer kb_scan et "
        "attendre avec job_status.\n"
        "2. Appeler kb_read avec la vue check : chaque constat a un statut, un nombre, des exemples "
        "et le parcours qui le traite. Dire ce qui n'a pas été vérifié et pourquoi.\n"
        "3. Résumer en quelques lignes, le plus utile d'abord, et demander à l'utilisateur quoi "
        "traiter.\n"
        "4. Pour les doublons exacts : kb_duplicates, puis plan_create (un titre et une "
        "rationale), une opération trash par copie non canonique avec plan_add_ops (reason "
        "exact_duplicate_non_canonical), plan_preview, puis plan_apply : l'utilisateur "
        "l'approuve. Ne jamais dire qu'un fichier est supprimé : il va à la corbeille et "
        "l'utilisateur peut annuler.\n"
        "5. Pour les noms : proposer une convention avec policy_propose, `naming` seul (un motif "
        "comme {{date:%Y-%m-%d}} {{type}} {{title}}, avec des champs que les documents ont). "
        "L'utilisateur voit des exemples et l'approuve ou la corrige ; les renommages partent "
        "aussitôt. Dire combien, quels noms restent et pourquoi, les moins sûrs, et que tct undo "
        "remet les anciens noms."
    ),
    "de": (
        "Der Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. kb_status aufrufen. Bei neuen oder geänderten Dateien kb_scan starten und mit "
        "job_status warten.\n"
        "2. kb_read mit der Sicht check aufrufen: jeder Befund hat Status, Anzahl, Beispiele und den "
        "Ablauf, der ihn behandelt. Sagen, was nicht geprüft wurde und warum.\n"
        "3. In wenigen Zeilen zusammenfassen, das Nützlichste zuerst, und den Benutzer fragen, was "
        "behandelt werden soll.\n"
        "4. Für exakte Duplikate: kb_duplicates, dann plan_create (ein Titel und eine rationale), "
        "mit plan_add_ops je nicht kanonischer Kopie eine trash-Operation (reason "
        "exact_duplicate_non_canonical), plan_preview, dann plan_apply: der Benutzer gibt ihn "
        "frei. Nie sagen, eine Datei sei gelöscht: sie kommt in den Papierkorb und der Benutzer "
        "kann es rückgängig machen.\n"
        "5. Für Namen: mit policy_propose eine Namensregel vorschlagen, nur `naming` (ein Muster "
        "wie {{date:%Y-%m-%d}} {{type}} {{title}}, aus Feldern, die die Dokumente haben). Der "
        "Benutzer sieht Beispiele und genehmigt oder ändert sie; die Umbenennungen laufen dann "
        "sofort. Sagen, wie viele, welche Namen bleiben und warum, die unsichersten, und dass tct "
        "undo die alten Namen wiederherstellt."
    ),
}
DISCOVER = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. Call kb_status. If the base has no documents, run kb_scan and wait with job_status.\n"
        "2. Call discovery_sample: it gives a round of varied documents (doc_id, path, why).\n"
        "3. Read each with doc_text. Find what a person or an agent needs to use the base: what it is "
        "for, where to find what, which documents decide, how files are named and filed, what to be "
        "careful with. Never edit README.md yourself.\n"
        "4. Call discovery_save with the doc_ids you read, your hypotheses and the sheet sections. "
        "Mark nothing as confirmed on your own.\n"
        "5. Repeat from 2 until the stop block says every zone is covered and a round changed "
        "nothing. Then call sheet_review: the user accepts each section there, or comments on it; write "
        "again what they comment on. If they answer in the chat, send the sections they confirm with "
        "status confirmed. discovery_save with close ends the session; it "
        "confirms nothing."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. Appeler kb_status. Si la base n'a aucun document, lancer kb_scan et attendre avec "
        "job_status.\n"
        "2. Appeler discovery_sample : il donne une série de documents variés (doc_id, chemin, raison).\n"
        "3. Lire chacun avec doc_text. Chercher ce qu'il faut à une personne ou un agent pour se servir "
        "de la base : à quoi elle sert, où trouver quoi, quels documents font foi, comment les "
        "fichiers sont nommés et rangés, à quoi faire attention. Ne jamais modifier README.md vous-même.\n"
        "4. Appeler discovery_save avec les doc_id lus, vos hypothèses et les sections de la fiche. "
        "Ne rien marquer comme confirmé de vous-même.\n"
        "5. Recommencer à 2 jusqu'à ce que le bloc stop indique que chaque zone est couverte et "
        "qu'une série n'a rien changé. Puis appeler sheet_review : l'utilisateur y accepte chaque "
        "section ou la commente ; réécrire ce qu'il commente. S'il répond dans la conversation, "
        "renvoyer les sections qu'il confirme avec le statut confirmed. "
        "discovery_save avec close termine la session ; il ne confirme rien."
    ),
    "de": (
        "Dem Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. kb_status aufrufen. Hat die Basis keine Dokumente, kb_scan starten und mit job_status "
        "warten.\n"
        "2. discovery_sample aufrufen: es liefert eine Runde verschiedener Dokumente (doc_id, Pfad, "
        "Grund).\n"
        "3. Jedes mit doc_text lesen. Herausfinden, was eine Person oder ein Agent braucht, um die "
        "Basis zu nutzen: wozu sie dient, wo was zu finden ist, welche Dokumente gelten, wie Dateien "
        "benannt und abgelegt werden, worauf zu achten ist. README.md nie selbst ändern.\n"
        "4. discovery_save mit den gelesenen doc_ids, den Hypothesen und den Abschnitten des Steckbriefs "
        "aufrufen. Nichts von sich aus als bestätigt markieren.\n"
        "5. Ab 2 wiederholen, bis der stop-Block meldet, dass jede Zone abgedeckt ist und eine Runde "
        "nichts geändert hat. Dann sheet_review aufrufen: dort nimmt der Benutzer jeden Abschnitt an "
        "oder kommentiert ihn; Kommentiertes neu schreiben. Antwortet er im Chat, die bestätigten "
        "Abschnitte mit dem Status confirmed senden. "
        "discovery_save mit close beendet die Sitzung; es bestätigt nichts."
    ),
}
ASK = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. Read the sheet below, then kb_read with the views glossary and memory.\n"
        "2. Map the question to nodes: look up its words in the glossary, then call search with "
        "mode any (it also finds concepts, entities and knowledge units).\n"
        "3. Call graph_query on those ids: the units ABOUT a concept, the fragment a unit comes "
        "from, what replaced it.\n"
        "4. Read the passages you will cite with doc_text (fragments=[locator]).\n"
        "5. Answer with sources: [path, locator](uri), the uri doc_text gave. Never cite as current a hit with superseded_by "
        "set or a unit whose validity is not in_force: say it was replaced, and by what."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. Lire la fiche ci-dessous, puis kb_read avec les vues glossary et memory.\n"
        "2. Relier la question à des nœuds : chercher ses mots dans le glossaire, puis appeler "
        "search avec mode any (il trouve aussi concepts, entités et unités de connaissance).\n"
        "3. Appeler graph_query sur ces ids : les unités ABOUT un concept, le fragment d'où vient "
        "une unité, ce qui l'a remplacée.\n"
        "4. Lire les passages à citer avec doc_text (fragments=[locator]).\n"
        "5. Répondre avec les sources : [chemin, locator](uri), l'uri donnée par doc_text. Ne jamais citer comme en vigueur un "
        "résultat avec superseded_by ou une unité dont validity n'est pas in_force : dire qu'elle "
        "a été remplacée, et par quoi."
    ),
    "de": (
        "Dem Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. Den Steckbrief unten lesen, dann kb_read mit den Sichten glossary und memory.\n"
        "2. Die Frage auf Knoten abbilden: ihre Wörter im Glossar suchen, dann search mit mode any "
        "aufrufen (findet auch Konzepte, Entitäten und Wissenseinheiten).\n"
        "3. graph_query auf diese ids aufrufen: die Einheiten ABOUT ein Konzept, das Fragment einer "
        "Einheit, was sie ersetzt hat.\n"
        "4. Die zu zitierenden Passagen mit doc_text (fragments=[locator]) lesen.\n"
        "5. Mit Quellen antworten: [Pfad, locator](uri), die uri aus doc_text. Nie einen Treffer mit superseded_by oder eine "
        "Einheit, deren validity nicht in_force ist, als gültig zitieren: sagen, dass sie ersetzt "
        "wurde, und wodurch."
    ),
}
TAXONOMY = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. Call kb_read with the view taxonomy and read the folders listed below. Read varied documents with "
        "discovery_sample and doc_text.\n"
        "2. Ask the user how they look for their documents. Propose a small taxonomy (a template of "
        "that view helps): a definition and a match rule per category.\n"
        "3. Save it with taxonomy_save as a draft, show it, then save it as validated: the user "
        "validates it.\n"
        "4. placement_suggest, job_status, then placement_plan and plan_preview. If unsure is above "
        "0, call placement_review once with the run_id: the user files those there. Show what moves "
        "and what stays undecided. The user approves the plan."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. Appeler kb_read avec la vue taxonomy et lire les dossiers listés plus bas. Lire des documents variés avec "
        "discovery_sample et doc_text.\n"
        "2. Demander à l'utilisateur comment il cherche ses documents. Proposer un petit plan de "
        "classement (un modèle de cette vue aide) : une définition et une règle match par "
        "catégorie.\n"
        "3. L'enregistrer avec taxonomy_save en brouillon, le montrer, puis l'enregistrer comme "
        "validé : l'utilisateur le valide.\n"
        "4. placement_suggest, job_status, puis placement_plan et plan_preview. Si unsure dépasse 0, "
        "appeler placement_review une fois avec le run_id : l'utilisateur y classe ces documents. "
        "Montrer ce qui bouge et ce qui reste indécis. L'utilisateur approuve le plan."
    ),
    "de": (
        "Der Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. kb_read mit der Sicht taxonomy aufrufen und die unten aufgeführten Ordner lesen. Verschiedene Dokumente mit "
        "discovery_sample und doc_text lesen.\n"
        "2. Den Benutzer fragen, wie er seine Dokumente sucht. Einen kleinen Ablageplan vorschlagen "
        "(eine Vorlage aus dieser Sicht hilft): je Kategorie eine Definition und eine "
        "match-Regel.\n"
        "3. Mit taxonomy_save als Entwurf speichern, zeigen, dann als validiert speichern: der "
        "Benutzer bestätigt ihn.\n"
        "4. placement_suggest, job_status, dann placement_plan und plan_preview. Ist unsure größer "
        "als 0, placement_review einmal mit der run_id aufrufen: Der Benutzer ordnet diese dort ein. "
        "Zeigen, was verschoben wird und was offen bleibt. Der Benutzer genehmigt den Plan."
    ),
}
VENTILATE = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. Call kb_read with the view taxonomy. Without a validated one, use the taxonomy prompt first.\n"
        "2. placement_suggest, then job_status; its result has the run_id.\n"
        '3. For the undecided documents: analyze with selection {{"placement_run": run_id}}, read '
        "each fragment with doc_text, and record a category with placement_set and an honest "
        "confidence.\n"
        "4. After the last batch, placement_review once with the run_id: the user confirms there and "
        "says when it is done.\n"
        "5. placement_plan, then plan_preview. Tell what moves, what is renamed (when a naming "
        "convention is approved), what stays and why. The user "
        "approves the plan.\n"
        "6. Once it is applied, kb_export with refresh: tell which registers the new documents "
        "completed, and which ones wait for the user."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. Appeler kb_read avec la vue taxonomy. Sans plan de classement validé, utiliser d'abord le prompt "
        "taxonomy.\n"
        "2. placement_suggest, puis job_status ; son résultat contient le run_id.\n"
        '3. Pour les documents indécis : analyze avec selection {{"placement_run": run_id}}, '
        "lire chaque fragment avec doc_text, et enregistrer une catégorie avec placement_set et une "
        "confiance honnête.\n"
        "4. Après le dernier lot, placement_review une fois avec le run_id : l'utilisateur y confirme "
        "et dit quand c'est fini.\n"
        "5. placement_plan, puis plan_preview. Dire ce qui bouge, ce qui change de nom (si une "
        "convention de nommage est approuvée), ce qui reste et pourquoi. "
        "L'utilisateur approuve le plan.\n"
        "6. Une fois le plan appliqué, kb_export avec refresh : dire quels registres les nouveaux "
        "documents complètent, et lesquels attendent l'utilisateur."
    ),
    "de": (
        "Der Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. kb_read mit der Sicht taxonomy aufrufen. Ohne bestätigten Ablageplan zuerst den taxonomy-Prompt "
        "verwenden.\n"
        "2. placement_suggest, dann job_status; das Ergebnis enthält die run_id.\n"
        '3. Für die offenen Dokumente: analyze mit selection {{"placement_run": run_id}}, jedes '
        "Fragment mit doc_text lesen und mit placement_set eine Kategorie samt ehrlicher "
        "Sicherheit festhalten.\n"
        "4. Nach dem letzten Stapel placement_review einmal mit der run_id: Der Benutzer bestätigt "
        "dort und sagt, wenn er fertig ist.\n"
        "5. placement_plan, dann plan_preview. Sagen, was verschoben wird, was umbenannt wird "
        "(wenn eine Namensregel genehmigt ist), was bleibt und warum. "
        "Der Benutzer genehmigt den Plan.\n"
        "6. Ist er ausgeführt, kb_export mit refresh: sagen, welche Register die neuen Dokumente "
        "ergänzen und welche auf den Benutzer warten."
    ),
}
PROFILE = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. profile_draft with no header: the profile file as it is now, and the schema.\n"
        "2. Look at a few real documents with doc_list, discovery_sample and doc_text.\n"
        "3. Propose the document types and fields that are missing: only the differences from a "
        "shipped profile, never text copied from a document.\n"
        "4. profile_draft with the header and the body, until check.valid is true. You cannot save "
        "a profile: the user reads the draft and saves it in the app."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. profile_draft sans header : le fichier du profil tel qu'il est, et le schéma.\n"
        "2. Regarder quelques vrais documents avec doc_list, discovery_sample et doc_text.\n"
        "3. Proposer les types de documents et les champs qui manquent : seulement les différences "
        "avec un profil livré, jamais un texte copié d'un document.\n"
        "4. profile_draft avec le header et le corps, jusqu'à ce que check.valid soit true. Vous ne "
        "pouvez pas enregistrer un profil : l'utilisateur lit le brouillon et l'enregistre dans "
        "l'application."
    ),
    "de": (
        "Der Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. profile_draft ohne header: die Profildatei, wie sie jetzt ist, und das Schema.\n"
        "2. Einige echte Dokumente mit doc_list, discovery_sample und doc_text ansehen.\n"
        "3. Die fehlenden Dokumenttypen und Felder vorschlagen: nur die Unterschiede zu einem "
        "mitgelieferten Profil, nie kopierten Text aus einem Dokument.\n"
        "4. profile_draft mit header und body, bis check.valid true ist. Sie können kein Profil "
        "speichern: Der Benutzer liest den Entwurf und speichert ihn in der App."
    ),
}
CAPITALISE = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. capitalise_list with pending_only. For documents with no knowledge units, run analyze "
        "at depth L3 first.\n"
        "2. For each document, read it with doc_get or doc_text, then capitalise_set: a value from "
        "0 to 1 and one sentence why.\n"
        "3. After the last batch, capitalise_review once: the user decides there. You cannot decide "
        "for them.\n"
        "4. capitalise_plan, then plan_preview. If approval.required is false, call plan_apply at "
        "once; otherwise the user approves the plan."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. capitalise_list avec pending_only. Pour les documents sans unité de connaissance, "
        "lancer d'abord analyze en profondeur L3.\n"
        "2. Pour chaque document, le lire avec doc_get ou doc_text, puis capitalise_set : une "
        "valeur de 0 à 1 et une phrase qui dit pourquoi.\n"
        "3. Après le dernier lot, capitalise_review une fois : l'utilisateur y décide. Vous ne "
        "décidez pas à sa place.\n"
        "4. capitalise_plan, puis plan_preview. Si approval.required est false, appeler "
        "plan_apply tout de suite ; sinon l'utilisateur approuve le plan."
    ),
    "de": (
        "Der Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. capitalise_list mit pending_only. Für Dokumente ohne Wissenseinheiten zuerst analyze "
        "mit Tiefe L3 ausführen.\n"
        "2. Jedes Dokument mit doc_get oder doc_text lesen, dann capitalise_set: ein Wert von 0 "
        "bis 1 und ein Satz mit der Begründung.\n"
        "3. Nach dem letzten Stapel capitalise_review einmal: Der Benutzer entscheidet dort. Sie "
        "entscheiden nicht für ihn.\n"
        "4. capitalise_plan, dann plan_preview. Ist approval.required false, sofort plan_apply "
        "aufrufen; sonst genehmigt der Benutzer den Plan."
    ),
}
BUNDLES = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. bundle_candidates, then job_status; read the groups with the run_id.\n"
        "2. For each real group, read the documents with doc_get or doc_text, then bundle_upsert: "
        "subject, synthesis, one canonical member, the role of the others and the relations with "
        "quotes. When two units clash, declare it with ku_upsert.\n"
        "3. Show each bundle. For a contradiction, show both statements and ask the user; then "
        "contradiction_resolve with their decision.\n"
        "4. Actions go by plan: plan_create, plan_add_ops (archive into _archive/<the folder it "
        "is in>), plan_preview. If approval.required is false, call plan_apply at once; otherwise "
        "the user approves."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. bundle_candidates, puis job_status ; lire les groupes avec le run_id.\n"
        "2. Pour chaque vrai groupe, lire les documents avec doc_get ou doc_text, puis "
        "bundle_upsert : sujet, synthèse, un membre canonical, le rôle des autres et les "
        "relations avec des citations. Quand deux unités se contredisent, le déclarer avec "
        "ku_upsert.\n"
        "3. Montrer chaque lot. Pour une contradiction, montrer les deux énoncés et demander à "
        "l'utilisateur ; puis contradiction_resolve avec sa décision.\n"
        "4. Les actions passent par un plan : plan_create, plan_add_ops (archive vers "
        "_archive/<le dossier où il se trouve>), plan_preview. Si approval.required est false, "
        "appeler plan_apply tout de suite ; sinon l'utilisateur approuve."
    ),
    "de": (
        "Der Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. bundle_candidates, dann job_status; die Gruppen mit der run_id lesen.\n"
        "2. Für jede echte Gruppe die Dokumente mit doc_get oder doc_text lesen, dann "
        "bundle_upsert: Thema, Zusammenfassung, ein canonical-Mitglied, die Rolle der anderen und "
        "die Beziehungen mit Zitaten. Widersprechen sich zwei Einheiten, mit ku_upsert melden.\n"
        "3. Jedes Bündel zeigen. Bei einem Widerspruch beide Aussagen zeigen und den Benutzer "
        "fragen; dann contradiction_resolve mit seiner Entscheidung.\n"
        "4. Aktionen laufen über einen Plan: plan_create, plan_add_ops (archive nach "
        "_archive/<der Ordner, in dem es liegt>), plan_preview. Ist approval.required false, "
        "sofort plan_apply aufrufen; sonst genehmigt der Benutzer."
    ),
}
BODY = {
    "bundles": BUNDLES,
    "capitalise": CAPITALISE,
    "check": CHECK,
    "discover": DISCOVER,
    "profile": PROFILE,
    "ask": ASK,
    "taxonomy": TAXONOMY,
    "ventilate": VENTILATE,
}
STATUS = {
    "en": "Base now: {tracked} documents, {duplicates} duplicates",
    "fr": "Base maintenant : {tracked} documents, {duplicates} doublons",
    "de": "Basis jetzt: {tracked} Dokumente, {duplicates} Duplikate",
}
EXTRA = {"en": "Extra instructions", "fr": "Consignes en plus", "de": "Zusätzliche Hinweise"}
SHORT = {  # every journey answers the same way (Gate G4: short answers)
    "en": "Answer briefly: a short summary first, lists and details only when the user asks. "
    "When something waits for the user, say what and where in one line.",
    "fr": "Répondre brièvement : un résumé court d'abord, listes et détails seulement sur demande. "
    "Quand une chose attend l'utilisateur, dire laquelle et où en une ligne.",
    "de": "Kurz antworten: zuerst eine kurze Zusammenfassung, Listen und Details nur auf Wunsch. "
    "Wartet etwas auf den Benutzer, in einer Zeile sagen, was und wo.",
}
VIEWS = {  # most clients show no resource to the model
    "en": "What kb_read gives for a view is also the resource tct://kb/<view>.",
    "fr": "Ce que kb_read donne pour une vue est aussi la ressource tct://kb/<view>.",
    "de": "Was kb_read für eine Sicht liefert, ist auch die Ressource tct://kb/<view>.",
}


SHEET_LIMIT = 4000


QUESTION = {"en": "Question", "fr": "Question", "de": "Frage"}


def prompt_text(
    prompt_id: str,
    lang: str,
    status: str | None,
    instructions: str,
    sheet: str | None = None,
    question: str = "",
) -> str:
    """The text of a prompt: the body (or a pointer to the skill), the status line, the sheet, the
    extras. ``sheet`` is already wrapped as untrusted document-derived text; it is cut, never
    unwrapped."""
    definition = PROMPTS[prompt_id]
    body = BODY[prompt_id][lang].format(skill=definition.skill)
    parts = [f"{body}\n{VIEWS[lang]}\n{SHORT[lang]}"]
    if status:
        parts.append(status)
    if sheet:
        parts.append(
            sheet
            if len(sheet) <= SHEET_LIMIT
            else sheet[:SHEET_LIMIT] + "\n[cut]\n" + UNTRUSTED_END
        )
    if question:
        parts.append(f"{QUESTION[lang]}: {question}")
    if instructions:
        parts.append(f"{EXTRA[lang]}: {instructions}")
    return "\n\n".join(parts)
