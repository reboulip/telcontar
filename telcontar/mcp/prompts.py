"""The seven prompts of the MCP surface (ADR-29), in English, French and German.

The ids are English and the same in every language; title, description and text are translated,
and the language is chosen when the server starts. Only the prompts of shipped journeys are
registered (``ENABLED``): today ``check``, the duplicate-cleanup slice of the health check. The
other six are written down, tested, and switched on by the phase that ships their skill.
"""

from __future__ import annotations

from typing import NamedTuple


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
            "en": PromptText("Health check", "Find exact duplicates and propose a cleanup plan."),
            "fr": PromptText(
                "Bilan de santé", "Trouver les doublons exacts et proposer un plan de nettoyage."
            ),
            "de": PromptText(
                "Gesundheitscheck",
                "Exakte Duplikate finden und einen Bereinigungsplan vorschlagen.",
            ),
        },
    ),
}

ENABLED = frozenset({"check"})

BODY = {
    "en": (
        "Follow the skill {skill} if it is installed. Otherwise:\n"
        "1. Call kb_status. If files are new or changed, run kb_scan and wait with job_status.\n"
        "2. Call kb_duplicates: each group names the copy to keep (canonical) and the copies.\n"
        "3. Create a plan with plan_create (title, and a rationale: the principle in one or two "
        "sentences, which the user reads in the approval form), add one trash operation per non-canonical copy with "
        "plan_add_ops (reason exact_duplicate_non_canonical; at most 10000 per plan), then plan_preview. Read the checks.\n"
        "4. Tell the user what the plan does and ask them to apply it with plan_apply: they "
        "approve in a form or in the terminal. Never say a file was removed: it goes to the trash "
        "and the user can undo it."
    ),
    "fr": (
        "Suivre la skill {skill} si elle est installée. Sinon :\n"
        "1. Appeler kb_status. S'il y a des fichiers nouveaux ou modifiés, lancer kb_scan et "
        "attendre avec job_status.\n"
        "2. Appeler kb_duplicates : chaque groupe nomme la copie à garder (canonical) et les copies.\n"
        "3. Créer un plan avec plan_create (titre, et une rationale : le principe en une ou "
        "deux phrases, que l'utilisateur lit dans le formulaire d'approbation), ajouter une opération trash par copie non canonique "
        "avec plan_add_ops (reason exact_duplicate_non_canonical), puis plan_preview. Lire les "
        "contrôles.\n"
        "4. Dire à l'utilisateur ce que fait le plan et lui demander de l'appliquer avec "
        "plan_apply : il approuve dans un formulaire ou dans le terminal. Ne jamais dire qu'un "
        "fichier est supprimé : il va à la corbeille et l'utilisateur peut annuler."
    ),
    "de": (
        "Der Skill {skill} folgen, wenn er installiert ist. Sonst:\n"
        "1. kb_status aufrufen. Bei neuen oder geänderten Dateien kb_scan starten und mit "
        "job_status warten.\n"
        "2. kb_duplicates aufrufen: jede Gruppe nennt die zu behaltende Kopie (canonical) und die Kopien.\n"
        "3. Mit plan_create einen Plan anlegen (Titel und eine rationale: das Prinzip in ein bis zwei "
        "Sätzen, die der Benutzer im Genehmigungsformular liest), mit plan_add_ops je nicht kanonischer Kopie eine "
        "trash-Operation hinzufügen (reason exact_duplicate_non_canonical), dann plan_preview. "
        "Die Prüfungen lesen.\n"
        "4. Dem Benutzer sagen, was der Plan tut, und ihn bitten, ihn mit plan_apply anzuwenden: "
        "er genehmigt im Formular oder im Terminal. Nie sagen, eine Datei sei gelöscht: sie "
        "kommt in den Papierkorb und der Benutzer kann es rückgängig machen."
    ),
}
STATUS = {
    "en": "Base now: {tracked} documents, {duplicates} duplicates",
    "fr": "Base maintenant : {tracked} documents, {duplicates} doublons",
    "de": "Basis jetzt: {tracked} Dokumente, {duplicates} Duplikate",
}
EXTRA = {"en": "Extra instructions", "fr": "Consignes en plus", "de": "Zusätzliche Hinweise"}


def prompt_text(prompt_id: str, lang: str, status: str | None, instructions: str) -> str:
    """The text of a prompt: the body (or a pointer to the skill), the status line, the extras."""
    definition = PROMPTS[prompt_id]
    body = BODY[lang].format(skill=definition.skill)
    parts = [body]
    if status:
        parts.append(status)
    if instructions:
        parts.append(f"{EXTRA[lang]}: {instructions}")
    return "\n\n".join(parts)
