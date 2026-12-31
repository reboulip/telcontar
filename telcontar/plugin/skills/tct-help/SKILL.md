---
name: tct-help
description: How to do something in telcontar itself, on which screen of the app or with which command (approve a plan, undo, empty the trash, start an analysis, change the profile, set the model). Load it before you answer any question about how telcontar works or where something is.
---

# tct-help — where things are

Answer with the way that fits where the user is: the screens in the app (`tct app` opens it), the
command in a terminal. Name only the screens, buttons and commands of this table, in the user's
language, exactly as written. If the table does not have what they ask for, say that you do not know
where it is; do not invent a screen or a command.

Some of these are for the user alone: approving, emptying the trash, saving the profile, setting the
model. Say where to do it. You cannot do it for them, and you never ask for a key.

`A > B` means: the entry A of the menu, then B on that screen.

| To | en | fr | de | Command |
|---|---|---|---|---|
| Add a folder as a base | **Bases** > **Add and scan** | **Bases** > **Ajouter et scanner** | **Basen** > **Hinzufügen und scannen** | `tct init`, then `tct scan` |
| Read the folder again after changes | **Dashboard** > **Scan now** | **Tableau de bord** > **Scanner maintenant** | **Übersicht** > **Jetzt scannen** | `tct scan` |
| Start an analysis: the user sees the estimate, then agrees | **Dashboard** > **Analyse the documents** | **Tableau de bord** > **Analyser les documents** | **Übersicht** > **Dokumente analysieren** | `tct analyze --run` |
| Read, approve or refuse a plan | **Plans** > **Approve and apply** | **Plans** > **Approuver et appliquer** | **Pläne** > **Genehmigen und anwenden** | `tct plan preview`, `tct plan approve`, `tct plan apply` |
| Rename the files by one convention: the assistant proposes it, the user approves | **Conversations** > **See how the base is doing** | **Conversations** > **Voir l'état de la base** | **Gespräche** > **Den Zustand der Basis sehen** | `tct rename` |
| Undo an applied plan | **Journal** > **Undo** | **Journal** > **Annuler** | **Journal** > **Rückgängig** | `tct undo` |
| Take a file back from the trash | **Journal** > **Restore** | **Journal** > **Restaurer** | **Journal** > **Wiederherstellen** | `tct restore` |
| Empty the trash for good: in a terminal only, never in the app | **Journal** > **Trash** | **Journal** > **Corbeille** | **Journal** > **Papierkorb** | `tct purge` |
| See or change the classification plan | **Classification** | **Classement** | **Ablageplan** | `tct taxonomy show` |
| Settle the documents telcontar is not sure about | **Reviews** | **Revues** | **Prüfungen** | `tct check` |
| Describe by hand the documents telcontar could not read well | **Reviews** > **Documents to read yourself** | **Revues** > **Documents à lire vous-même** | **Prüfungen** > **Dokumente zum Selbstlesen** | `tct app` |
| Change the kinds of documents and the fields (the profile of the base) | **Settings** > **Edit the profile of this base** | **Réglages** > **Modifier le profil de cette base** | **Einstellungen** > **Profil dieser Basis bearbeiten** | none |
| Have the assistant propose document types that fit; the user saves them | **Conversations** > **Prepare a profile** | **Conversations** > **Préparer un profil** | **Gespräche** > **Ein Profil vorbereiten** | none |
| Set the model and its key | **Settings** > **Your model** | **Réglages** > **Votre modèle** | **Einstellungen** > **Ihr Modell** | `tct setup` |
| Choose what needs an approval | **Settings** > **Your approval** | **Réglages** > **Votre accord** | **Einstellungen** > **Ihre Zustimmung** | `tct policy show` |
| Choose what may leave the computer | **Settings** > **Text sent out** | **Réglages** > **Texte envoyé à l'extérieur** | **Einstellungen** > **Nach außen gesendeter Text** | none |
| Change the language of the app | **Settings** > **Language of the app** | **Réglages** > **Langue de l'application** | **Einstellungen** > **Sprache der App** | `tct setup` |
| Install a new version | **Settings** > **Look for a new version** | **Réglages** > **Chercher une nouvelle version** | **Einstellungen** > **Nach einer neuen Version suchen** | `tct update` |
| Start a new conversation | **Conversations** > **New chat** | **Conversations** > **Nouvelle conversation** | **Gespräche** > **Neues Gespräch** | none |

For the state of the base itself (what is new, what waits), do not guess: call `kb_status`, or
`kb_read` with the view `check`.
