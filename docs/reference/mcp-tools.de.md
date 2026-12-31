# Referenz der MCP-Werkzeuge

Diese Seite listet auf, was der MCP-Server von telcontar (`tct mcp`) anbietet: Werkzeuge,
Ressourcen, Prompts und Skills. Jeder Werkzeugaufruf geht über den lokalen Daemon an genau einen
Befehl des Kerns; der Server behält keinen Zustand. Entwurf und vollständige Regeln stehen in der
[Spezifikation der MCP-Oberfläche](../developer/v2/specs/mcp-surface.md) (englisch).

## Regeln für alle Werkzeuge

- **Basis.** Die meisten Werkzeuge nehmen ein optionales `kb`: die Kennung einer Basis oder einen
  **absoluten** Wurzelpfad. Ohne diese Angabe nimmt der Server die Option `--kb` von `tct mcp`,
  sonst die Basis, die den aktuellen Ordner enthält, sonst die einzige offene Basis. `kb_init`,
  `job_status` und `job_cancel` nehmen kein `kb`.
- **Ergebnis.** Jedes Werkzeug gibt ein Ausgabeschema an und liefert strukturierten Inhalt. Der
  Textteil enthält eine kurze Zusammenfassung in einer Zeile, danach dasselbe Ergebnis als JSON.
- **Annotationen.** Unten bedeutet „nur lesend“, dass `readOnlyHint` wahr ist, „schreibend“, dass es
  falsch ist, und „idempotent“, dass `idempotentHint` wahr ist. Nur bei `plan_apply`
  und `naming_apply` ist `destructiveHint` wahr. `openWorldHint` ist immer falsch.
- **Listen** sind in Seiten geteilt: Geben Sie `next_cursor` (oder `offset`) zurück, um die nächste
  Seite zu erhalten.
- **Aufgaben.** Ein langer Vorgang liefert sofort eine `job_id`. Verfolgen Sie ihn mit `job_status`.
- **Fehler** sind ein `isError`-Ergebnis mit strukturiertem Inhalt `{code, message, hint, data?}`.
  Die stabilen Codes stehen in der Tabelle [Error
  codes](../developer/v2/specs/mcp-surface.md#error-codes) der Spezifikation.
- **Kein Löschen.** Kein Werkzeug löscht, leert den Papierkorb oder macht etwas rückgängig. Eine
  Dateiänderung läuft über einen Plan, den der Benutzer genehmigt; eine entfernte Datei kommt in den
  Papierkorb.

## Was nur der Benutzer entscheidet

Das Modell schlägt vor; der Benutzer entscheidet. Für manche Handlungen gibt es **kein Werkzeug für
das Modell**. Ein Mensch erledigt sie im Terminal (`tct`), in der App (`tct app`) oder in einer
Ansicht:

- einen Plan genehmigen, ändern oder ablehnen (das Formular von `plan_apply`, die Plan-Ansicht, die
  App, `tct plan approve`);
- einen Plan rückgängig machen, aus dem Papierkorb wiederherstellen, den Papierkorb leeren
  (`tct undo`, `tct restore`, `tct purge`);
- eine gespeicherte Richtlinie außerhalb des Formulars von `policy_propose` genehmigen
  (`tct policy approve`) oder eine Richtlinie widerrufen (`tct policy revoke`);
- das Profil der Basis, die Einstellungen und die Modellanbieter bearbeiten (die App).

Der Kern verweigert einem MCP-Akteur diese Befehle mit `approval_required`, außer dem Widerruf einer
Richtlinie. Der Server kann trotzdem die Antwort des Benutzers auf ein Formular oder in einer
Ansicht weitergeben: Sie genehmigt, ändert oder verwirft einen Plan oder genehmigt eine Richtlinie.

Andere Schreibvorgänge erhöhen das Vertrauen. Der Server fragt dann den Benutzer in einem
**Formular** (MCP-Elicitation) oder übernimmt die Worte des Benutzers aus dem Gespräch. Bei jedem
Werkzeug unten steht, welcher Weg gilt. Ein Client ohne Formulare erhält `approval_required` für
einen Schreibvorgang, der ein Formular braucht. Ein abgelehntes oder abgebrochenes Formular ändert
nichts. Einzelheiten (englisch): [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation) und
[Trust rule](../developer/v2/specs/safety-policy.md#trust-rule).

---

## Basis

### `kb_init`

Eine Wissensbasis (`.tct/`) in einem vorhandenen Ordner anlegen oder die bereits vorhandene Basis
melden. Die neue Basis ist sofort offen.

- **Eingaben:** `path` (absolut), `name?`, `profile?` (die Kennung eines mitgelieferten Profils;
  Vorgabe `generic`).
- **Annotationen:** schreibend, idempotent. Kein `kb`.
- **Ergebnis:** `{kb_id, root, name, profile, schema_version, created}`.

### `kb_scan`

Den Bestand auffrischen: neue, geänderte, verschobene und fehlende Dateien. Läuft bereits ein Scan,
lautet die Antwort `job_running` mit seiner `job_id`.

- **Eingaben:** `kb?`.
- **Annotationen:** schreibend, idempotent. Eine Aufgabe.
- **Ergebnis:** `{job_id}`.

### `kb_status`

Zustand der Basis, ähnlich wie bei Git: Zahlen, letzter Scan, laufende Aufgaben, Zuverlässigkeit und
nächste Schritte. Zuerst aufrufen.

- **Eingaben:** `kb?`, `path?` (ein Ordner), `state?` (eine Liste), `type?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:**
  `{v, kb, filters, last_scan, jobs, documents, files, knowledge, reliability, suggestions, readme, readme_hint}`.

### `kb_dashboard`

Dem Benutzer die Übersicht der Basis als Seite zeigen (Ansicht `ui://tct/dashboard`). Nur wenn der
Benutzer die Basis sehen möchte; für die eigenen Antworten des Modells ist `kb_status` das Werkzeug.

- **Eingaben:** `kb?`.
- **Annotationen:** nur lesend, idempotent. Öffnet eine Ansicht.
- **Ergebnis:** wie `kb_status`.
- **Spezifikation (englisch):** [MCP Apps](../developer/v2/specs/mcp-surface.md#mcp-apps).

### `kb_read`

Eine Sicht der Basis lesen. Das ist der erste Weg, weil die meisten Clients dem Modell keine
Ressourcen zeigen; die Ressource `tct://kb/<view>` ist der andere. Zustand und Verlauf haben eigene Werkzeuge, `kb_status` und `kb_log`.

- **Eingaben:** `view` (`profile`, `taxonomy`, `readme`, `glossary`, `memory`, `check` oder
  `policy`), `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{view, content}`; `content` ist das JSON der [Ressource](#resources).

### `profile_draft`

Das Profil der Basis vorbereiten, ohne es zu schreiben. Ohne `header` liefert das Werkzeug die
eigene Profildatei der Basis (oder einen neuen Kopf, der das mitgelieferte Profil erweitert) und das
Schema eines Kopfes. Mit `header` führt es die Prüfungen eines Speicherns aus. Nur der Benutzer
speichert ein Profil, in der App: Einstellungen, „Profil dieser Basis bearbeiten“. `kb_read` mit der
Ansicht `profile` liefert dagegen das zusammengeführte Profil, geerbte Teile eingeschlossen.

- **Eingaben:** `header?` (der YAML-Kopf als Objekt), `body?` (Anleitung in Markdown), `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{file}` (`profile`, `header`, `body`, `digest`, `builtins`, `json_schema`) oder
  `{check: {valid, errors, document_types}}`. Jeder Fehler hat einen `pointer` (die Stelle im Kopf)
  und eine `message`. Ein Profil, das die Richtlinie des Rechners verbietet, ergibt den Fehler
  `policy_locked`.
- **Spezifikation (englisch):** [Profiles](../developer/v2/specs/profiles.md).

### `kb_log`

Der Verlauf der Basis, das Neueste zuerst, in Seiten geteilt.

- **Eingaben:** `kb?`, `since?`, `until?`, `kinds?`, `limit?`, `cursor?`, `order?` (`asc` oder
  `desc`).
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{events, next_cursor}`.

### `kb_duplicates`

Gruppen identischer Dateien (gleiche Bytes) aus dem letzten Scan. Jede Gruppe nennt die Kopie, die
bleibt (`canonical`), und die anderen Kopien, die ein Aufräumplan in den Papierkorb legen kann.

- **Eingaben:** `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{groups, files, extra}`; `extra` zählt die Kopien über die kanonischen hinaus.

## Dokumente

### `doc_list`

Dokumente mit ihrem Zustand und ihrer Wissensstufe, gefiltert und in Seiten geteilt.

- **Eingaben:** `kb?`, `state?` (eine Liste), `level?`, `path_prefix?`, `limit?`, `cursor?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{items, next_cursor}`.

### `doc_get`

Ein Dokument, nach Kennung oder nach Pfad relativ zur Basis: Zustand, Verlauf, Versionen und Felder
mit ihrer Herkunft.

- **Eingaben:** `doc`, `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** der Datensatz des Dokuments (`doc_id`, `path`, `state`, `content_id`, `level`,
  `fields`, …).

### `doc_text`

Der Text eines Dokuments in ganzen Fragmenten, Seite für Seite. Lesen Sie, bis `next_cursor` null
ist. Bei einem MCP-Client durchläuft jeder Aufruf die Prüfungen für Versand und Vertraulichkeit und
wird im Versandprotokoll vermerkt; eine Ablehnung ist `egress_blocked`.

- **Eingaben:** `doc`, `kb?`, `fragments?` (Kennungen oder Fundstellen von Fragmenten), `cursor?`,
  `max_chars?` (1.000 bis 200.000; Vorgabe 40.000).
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{doc_id, uri, content_id, chars, fragment_count, fragments, next_cursor, scanned_pages}`. `uri`
  ist die `file://`-Adresse der Datei, um aus einer Antwort darauf zu verweisen. `scanned_pages`: Seiten, die
  aus einem Bild gelesen wurden; ein Wort kann falsch sein. Ein langer Scan antwortet `job_running`, solange
  Seiten fehlen: Fragen Sie erneut.
- **Spezifikation (englisch):** [Rules for every
  tool](../developer/v2/specs/mcp-surface.md#rules-for-every-tool).

### `doc_image`

Eine Seite einer PDF-Datei oder einer PNG-, JPEG- oder TIFF-Datei als JPEG-Bild, für ein Modell, das sieht:
eine Zeichnung, ein Diagramm, eine Tabelle oder ein Scan, dessen Text zweifelhaft ist. Die Bilder in
Office-Dateien werden nicht gegeben.

- **Eingaben:** `doc`, `page?` (ab 1; Vorgabe 1), `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Prüfungen:** die von `doc_text`, und jeder Aufruf wird im Versandprotokoll vermerkt. Ein Bild lässt sich
  nicht maskieren: Wenn eine Vertraulichkeitsregel personenbezogene Daten maskiert oder sperrt, liest zuerst
  die Texterkennung dieses Rechners das Bild. Es wird abgelehnt (`egress_blocked`), wenn es solche Daten
  zeigt (`pii:<class>`) oder nicht geprüft werden kann (`pii_unchecked`: Ein Modell ist nicht installiert).
  Ein Gesicht, eine Unterschrift oder Handschrift sieht diese Prüfung nicht.
- **Ergebnis:** das Bild und `{doc_id, uri, content_id, page, pages, mime, width, height}`.
- **Spezifikation (englisch):** [Rules for every
  tool](../developer/v2/specs/mcp-surface.md#rules-for-every-tool).

### `doc_set_metadata`

Profilfelder eines Dokuments schreiben. Jeder Wert trägt eine Quelle, ein Vertrauen von 0 bis 1,
einen Erzeuger und dort, wo das Profil es verlangt, einen Beleg (ein Fragment und ein Zitat). Ein
Feld außerhalb des Profils wird abgelehnt, ebenso ein `type`, der nicht zu seinen Dokumenttypen
gehört, gleich aus welcher Quelle (der Fehler nennt die gültigen Kennungen). Ein vom Modell
gelesener Wert überschreibt nie einen Wert des Benutzers.

- **Eingaben:** `doc`, `fields` (eine Zuordnung von Feldname zu Wert), `reason?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Benutzer:** Senden Sie `source: human` nur für einen Wert, den der Benutzer gerade in diesem
  Gespräch genannt hat, in seinen Worten. Er wird als seine Aussage gespeichert (Erzeuger `chat`).
- **Ergebnis:** `{doc_id, fields}`.
- **Spezifikation (englisch):** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

### `doc_set_state`

Den Zustand eines Dokuments setzen. `exclude` und `quarantine` senken das Vertrauen: Ein Modell darf
sie senden. `include`, `release` und `validate` erhöhen das Vertrauen.

- **Eingaben:** `doc`, `state` (`exclude`, `quarantine`, `include`, `release` oder `validate`),
  `reason?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Benutzer:** `include`, `release` und `validate` fragen den Benutzer in einem Formular; ohne
  Formulare werden sie abgelehnt (`approval_required`).
- **Ergebnis:** `{doc_id, state, changed}`.
- **Spezifikation (englisch):** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

### `note_save`

Eine Notiz speichern (eine neue Datei in `.tct/notes/`, nie überschrieben) oder dem Gedächtnis der
Basis eine dauerhafte Anweisung hinzufügen (`.tct/memory.md`, lesbar unter `tct://kb/memory`).

- **Eingaben:** `kind` (`note` oder `memory`), `text`, `name?`, `kb?`.
- **Annotationen:** schreibend.
- **Ergebnis:** `{kind, path, chars}`.

## Aufgaben

### `job_status`

Zustand, Fortschritt und Ergebnis einer Aufgabe. Das Werkzeug wartet bis zu 10 Sekunden auf das Ende
der Aufgabe: Rufen Sie es erneut auf, solange der Zustand `queued` oder `running` ist.

- **Eingaben:** `job_id`.
- **Annotationen:** nur lesend, idempotent. Kein `kb`.
- **Ergebnis:**
  `{job_id, kind, kb, state, progress, result, error, created_at, started_at, ended_at}`.
- **Spezifikation (englisch):** [Jobs and
  tasks](../developer/v2/specs/mcp-surface.md#jobs-and-tasks).

### `job_cancel`

Eine laufende Aufgabe abbrechen. Eine bereits beendete Aufgabe bleibt, wie sie ist.

- **Eingaben:** `job_id`.
- **Annotationen:** schreibend, idempotent. Kein `kb`.
- **Ergebnis:** wie `job_status`.
- **Spezifikation (englisch):** [Jobs and
  tasks](../developer/v2/specs/mcp-surface.md#jobs-and-tasks).

## Pläne

Jede Dateiänderung läuft über einen Plan: `plan_create`, `plan_add_ops`, `plan_preview`, dann
genehmigt der Benutzer und `plan_apply` führt ihn aus. Vorgänge und Planzustände stehen in [Safety
and policy](../developer/v2/specs/safety-policy.md#operations) (englisch).

### `plan_create`

Einen leeren Plan beginnen. Noch ändert sich nichts. Der Benutzer liest den Titel und die
Begründung.

- **Eingaben:** `title`, `rationale` (höchstens 500 Zeichen), `taxonomy_version?`, `kb?`.
- **Annotationen:** schreibend.
- **Ergebnis:** `{plan_id, title, state, revision, op_count}`.

### `plan_add_ops`

Einem Plan typisierte Vorgänge hinzufügen: `move`, `rename`, `mkdir`, `trash`, `quarantine`,
`archive`, `write_file`, `set_category`. Ein Dokument wird durch seine Kennung benannt. Der Plan
wird wieder zum Entwurf.

- **Eingaben:** `plan_id`, `ops`, `kb?`.
- **Annotationen:** schreibend.
- **Ergebnis:** `{plan_id, title, state, revision, op_count}`.
- **Spezifikation (englisch):** [Safety and policy,
  Operations](../developer/v2/specs/safety-policy.md#operations).

### `plan_preview`

Zeigen, was ein Plan tun würde und was zu prüfen ist (Kollisionen, lange Pfade, schlechte Namen).
Liefert das `confirm_token` dieser Revision. Ist `approval.required` falsch, ruft das Modell sofort
`plan_apply` auf. Sonst öffnet sich die Plan-Ansicht (`ui://tct/plan`), oder das Ergebnis enthält
für einen Client ohne Ansichten einen `view_link`, und das Modell ruft `plan_wait` auf.

- **Eingaben:** `plan_id`, `limit?`, `kb?`.
- **Annotationen:** schreibend, idempotent (es speichert die Vorschau und das Token). Öffnet eine
  Ansicht.
- **Ergebnis:**
  `{plan_id, revision, state, confirm_token, ok, counts, changes, checks, truncated, approval, …}`.

### `plan_wait`

Direkt nach `plan_preview` warten, bis der Benutzer den Plan in der Ansicht oder über den Link
genehmigt oder ablehnt. Ein Aufruf dauert 50 s bei einem Client mit Ansichten, sonst 5 Minuten. Ist
`answered` falsch: erneut aufrufen. Eine Genehmigung in der Ansicht startet auch die Ausführung
(`job_id`).

- **Eingaben:** `plan_id`, `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{plan_id, revision, state, rejection, approved_via, job_id, answered}`.

### `plan_apply`

Einen vom Benutzer genehmigten Plan ausführen. Dateien werden verschoben, nie gelöscht, und jeder
Vorgang wird protokolliert. Ein erneuter Aufruf bei einem ausgeführten Plan ändert nichts.

- **Eingaben:** `plan_id`, `confirm_token?` (aus der letzten Vorschau), `kb?`.
- **Annotationen:** **zerstörend**, idempotent. Eine Aufgabe.
- **Benutzer:** Braucht der Plan eine Genehmigung, fragt der Server den Benutzer in einem Formular.
  Ohne Formular antwortet er `approval_required`; ein abgelehntes Formular ergibt
  `plan_not_approved`. Das `confirm_token` allein genehmigt nie einen Plan.
- **Ergebnis:** `{plan_id, job_id, state}`.
- **Spezifikation (englisch):** [Elicitation](../developer/v2/specs/mcp-surface.md#elicitation).

## Analyse und Suche

### `analyze`

Eine Analyse vorbereiten; hier wird kein Modell aufgerufen. Ohne `worklist_id` startet das Werkzeug
eine Aufgabe, deren Ergebnis die Kostenschätzung und die `worklist_id` enthält. Mit `worklist_id`
liefert es den nächsten Stapel von Fragmenten zum Lesen (`doc_text`) und Feldern zum Schreiben
(`doc_set_metadata`). Skill: `tct-analyse-document`.

- **Eingaben:** `depth?` (`L2` oder `L3`; Vorgabe `L2`), `selection?`, `worklist_id?`,
  `batch_tokens?` (Vorgabe 30.000), `model?`, `kb?`.
- **Annotationen:** schreibend (es aktualisiert die Arbeitsliste). Eine Aufgabe ohne `worklist_id`.
  Ein Text gilt als angeboten, wenn `doc_text` ihn liest, nicht wenn der Stapel ausgegeben wird.
- **Ergebnis:** `{job_id}` oder `{batch}`.
- **Spezifikation (englisch):** [Analysis
  contract](../developer/v2/specs/mcp-surface.md#analysis-contract).

### `search`

Volltextsuche, das Beste zuerst: Feldwerte, Fragmente, Notizen, Konzepte, Entitäten und
Wissenseinheiten. Wortendungen spielen keine Rolle („Vertrag“ findet „Verträge“). Ein Treffer zeigt
die Textstelle um die Wörter, außer die Freigaberegel hält sie zurück: Mehr lesen Sie mit `doc_text`. Ein Treffer mit gesetztem `superseded_by` oder eine Einheit, die
nicht `in_force` ist, gehört zur Vergangenheit.

- **Eingaben:** `query` (1 bis 500 Zeichen), `limit?` (Vorgabe 20), `mode?` (`all` oder `any`),
  `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{query, hits}`.
- **Spezifikation (englisch):** [Dialogue
  tools](../developer/v2/specs/mcp-surface.md#dialogue-tools).

## Wissensgraph

### `graph_query`

Den Wissensgraphen mit einer einzigen lesenden Cypher-Anweisung abfragen (`MATCH`, `OPTIONAL MATCH`,
`WITH`, `UNWIND`, `RETURN`; höchstens 4 Sprünge, höchstens 200 Zeilen). Liefert die Zeilen, den
durchlaufenen Teilgraphen und die Pfade.

- **Eingaben:** `cypher`, `params?`, `limit?` (Vorgabe 200), `view?` (`paths` oder `mermaid`),
  `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{engine, columns, rows, truncated, subgraph, paths, view_text}`.
- **Spezifikation (englisch):** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `graph_show`

Einmal je Antwort aus dem Graphen: dem Benutzer die zitierten Knoten und ihre Nachbarn zeigen
(Ansicht `ui://tct/subgraph`).

- **Eingaben:** `ids` (Kennungen von Knoten), `kb?`.
- **Annotationen:** nur lesend, idempotent. Öffnet eine Ansicht.
- **Ergebnis:** `{seed, engine, seeds, nodes, relations, truncated}`.
- **Spezifikation (englisch):** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `graph_upsert`

Konzepte, Personen, Organisationen, Ereignisse und Beziehungen hinzufügen oder aktualisieren,
jeweils mit Quelle, Vertrauen, Erzeuger und Beleg. Ein Knoten mit derselben Bezeichnung wird
aktualisiert, nicht verdoppelt. Nichts wird gelöscht: Eine Beziehung endet mit `valid_to`.

- **Eingaben:** `nodes?`, `relations?`, `reason?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Benutzer:** Senden Sie `validated`, `rejected`, `source: human` oder eine Zusammenführung nur
  für das, was der Benutzer gerade in diesem Gespräch gesagt hat. Es wird als seine Aussage
  gespeichert.
- **Ergebnis:** `{nodes, relations}`.
- **Spezifikation (englisch):** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

### `ku_upsert`

Wissenseinheiten festhalten: einzelne Aussagen (eine Entscheidung, eine Definition, eine
Anforderung, …) mit Fragment, Zitat, Quelle, Erzeuger und Vertrauen. `replaces` kennzeichnet eine
ältere Einheit als ersetzt. Zwei Einheiten, die sich widersprechen, werden in `contradictions`
angegeben.

- **Eingaben:** `units?`, `contradictions?`, `reason?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Benutzer:** Ein Modell bestätigt nie eine Einheit. Nur der Benutzer löst einen Widerspruch auf
  (`contradiction_resolve` oder `tct contradictions resolve`).
- **Ergebnis:** `{units, contradictions}`.
- **Spezifikation (englisch):** [Graph tools](../developer/v2/specs/mcp-surface.md#graph-tools).

## Erkundung

### `discovery_sample`

Die Erkundungssitzung öffnen oder fortsetzen und die nächste Runde von Dokumenten zum Lesen
erhalten: eine kleine, vielfältige Stichprobe mit dem Grund für jede Wahl. Eine nicht gespeicherte
Runde wird erneut ausgegeben. Skill: `tct-discover`.

- **Eingaben:** `session_id?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Ergebnis:**
  `{session_id, round, resumed, picks, population, zones, hypotheses, stop, sheet_version, comments}`;
  `comments` ist das, was der Benutzer im Steckbrief neu geschrieben haben will.
- **Spezifikation (englisch):** [Discovery
  tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

### `discovery_save`

Eine Erkundungsrunde speichern: die gelesenen oder übersprungenen Dokumente, die Hypothesen und die
Abschnitte des Steckbriefs. Der Steckbrief erscheint in der `README.md` der Basis, zwischen den
tct-Markierungen. Er sagt einer Person oder einem Agenten, wie die Basis zu nutzen ist, in den
Abschnitten `purpose`, `where_to_find`, `reference_documents`, `naming`, `careful`, `key_concepts` und
`main_actors`; ein Abschnitt ohne Text entfällt. `close` beendet die Sitzung und bestätigt nichts.

- **Eingaben:** `session_id`, `read?`, `skipped?`, `hypotheses?`, `sections?`, `close?`, `reason?`,
  `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Benutzer:** Senden Sie `confirmed` nur für einen Punkt, den der Benutzer gerade in diesem
  Gespräch bestätigt hat. Eine Hypothese überschreibt nie einen bestätigten Abschnitt.
- **Ergebnis:**
  `{session_id, round, read, skipped, hypotheses, sections, dropped, replaced_comments, readme, readme_hint, sheet_version, stop}`.
- **Spezifikation (englisch):** [Discovery
  tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

### `sheet_review`

Sobald der Steckbrief geschrieben ist: ihn öffnen (`ui://tct/review`), damit der Benutzer jeden
Abschnitt annimmt oder sagt, was neu zu schreiben ist.

- **Eingaben:** `kb?`.
- **Annotationen:** nur lesend, idempotent. Öffnet eine Ansicht.
- **Ergebnis:** `{text, version, sections, readme, pending_edits}`; ein Abschnitt kann einen `comment`
  tragen.
- **Spezifikation (englisch):** [Discovery tools](../developer/v2/specs/mcp-surface.md#discovery-tools).

## Ablageplan, Zuordnung und Richtlinie

### `taxonomy_save`

Den ganzen Ablageplan schreiben (Kategorien, Regeln, Benennung) oder einen Entwurf aus einem
`template` des Profils beginnen. Eine bestätigte Version wird nie umgeschrieben: Eine Änderung
ergibt den nächsten Entwurf. Öffnet die Ansicht des Ablageplans (`ui://tct/taxonomy`).

- **Eingaben:** `version?` (zu lesen in `tct://kb/taxonomy`), `taxonomy?`, `template?`, `status?`
  (`draft` oder `validated`), `reason?`, `kb?`.
- **Annotationen:** schreibend, idempotent. Öffnet eine Ansicht.
- **Benutzer:** Eine Bestätigung fragt den Benutzer in einem Formular. Sie setzt auch eine
  Richtlinie für diese Version in Kraft (`policy` im Ergebnis).
- **Ergebnis:** `{version, status, created, changed, file, summary, warnings, policy}`.
- **Spezifikation (englisch):** [Taxonomy
  tools](../developer/v2/specs/mcp-surface.md#taxonomy-tools).

### `placement_suggest`

Für jedes Dokument eine Kategorie des Ablageplans vorschlagen; nichts wird verschoben. Ohne `run_id`
startet das Werkzeug eine Aufgabe, deren Ergebnis die `run_id` enthält. Mit `run_id` liefert es eine
Seite der Vorschläge.

- **Eingaben:** `run_id?`, `selection?`, `taxonomy_version?`, `undecided_only?`, `offset?`, `limit?`
  (Vorgabe 100), `kb?`.
- **Annotationen:** schreibend, idempotent. Eine Aufgabe ohne `run_id`.
- **Ergebnis:** `{job_id}` oder `{page}`.
- **Spezifikation (englisch):** [Placement
  tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_set`

Die Kategorie von Dokumenten festhalten (Kategorien aus `tct://kb/taxonomy`), mit einem ehrlichen
Vertrauenswert. Eine bestätigte Zuordnung wird nie ersetzt.

- **Eingaben:** `placements`, `source?` (`model` oder `human`), `run_id?`, `model?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Benutzer:** Senden Sie `source: human` nur für eine Wahl, die der Benutzer gerade in diesem
  Gespräch getroffen hat. Sie wird als seine Aussage gespeichert.
- **Ergebnis:** `{written, unchanged, dropped}`.
- **Spezifikation (englisch):** [Placement
  tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_review`

Wenn der letzte Stapel eines Laufs festgehalten ist: die Prüfansicht öffnen (`ui://tct/review`), in
der der Benutzer die Vorschläge bestätigt oder ändert. Ein Aufruf je Lauf, dann `placement_plan`.

- **Eingaben:** `run_id`, `offset?`, `limit?` (1 bis 200; Vorgabe 50), `kb?`.
- **Annotationen:** nur lesend, idempotent. Öffnet eine Ansicht.
- **Ergebnis:** `{batch_id, kind, total, rows, options}`, die unsichersten zuerst.
- **Spezifikation (englisch):** [Placement
  tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `placement_plan`

Den Plan eines Ablagelaufs entwerfen (standardmäßig des neuesten): Ordner, Verschiebungen und
Kategorien der entschiedenen Dokumente, dazu ihre neuen Namen, wenn eine genehmigte Namensregel gilt und
die Felder des Namens sicher sind. Nichts ändert sich: Zeigen Sie ihn mit `plan_preview`. Liegt
`remaining` über 0: erneut aufrufen, sobald dieser Plan ausgeführt ist.

- **Eingaben:** `rationale`, `run_id?`, `kb?`.
- **Annotationen:** schreibend.
- **Ergebnis:** `{plan_id, title, state, revision, op_count, remaining, unsure}`.
- **Spezifikation (englisch):** [Placement
  tools](../developer/v2/specs/mcp-surface.md#placement-tools).

### `policy_propose`

Vorschlagen, welche Vorgänge ohne Rückfrage beim Benutzer laufen dürfen (Genehmigungsmodus
`policy`). Ein Ablageplan, den die Richtlinie nennt, muss bestätigt sein. Ein abgelehnter Vorschlag
wird aufbewahrt und ändert nichts.

- **Eingaben:** `policy`, `rationale` (1 bis 500 Zeichen), `kb?`. `policy` hat `structure`, `naming`
  oder beides. Ohne `structure` ändert sich nur die Benennung: Jede andere gesendete Regel entfällt,
  und die geltenden Regeln bleiben.
- **Annotationen:** schreibend, idempotent. Öffnet die Richtlinien-Ansicht (`ui://tct/plan`).
- **Benutzer:** Der Server fragt den Benutzer in einem Formular. Ohne Formular ist `approval` gleich
  `not_asked`; der Benutzer kann `tct policy approve` ausführen. Mit `naming` ohne `structure` zeigt das
  Formular, wie viele Dokumente umbenannt werden, bis zu drei Namen vorher und nachher und wie viele ihren
  Namen behalten; sobald der Benutzer zustimmt, starten die Umbenennungen sofort.
- **Ergebnis:** `{version, digest, status, created, approval, examples, to_rename, left_aside, renamed}`.
  Mit einem `naming`: einige Dokumente und der Name, den jedes bekäme, wie viele umbenannt würden, und wie
  viele einen anderen Namen behalten, nach Grund. `renamed`, nach einer solchen Zustimmung im Formular:
  `renames`, `left_aside`, `least_sure`, `plan_id`, `approval_required` und `job_id`. Bei
  `approval_required` wartet der Plan.
- **Spezifikation (englisch):** [Policy tool](../developer/v2/specs/mcp-surface.md#policy-tool).

### `naming_apply`

Alle Dokumente der Basis umbenennen, die nicht der vom Benutzer genehmigten Namenskonvention folgen.
Dokumente, denen ein Feld fehlt oder deren Felder nicht sicher genug sind, behalten ihren Namen.

- **Eingaben:** `kb?`.
- **Annotationen:** schreibend, destruktiv, idempotent.
- **Benutzer:** keine Frage: Die Genehmigung der Konvention ist die Entscheidung. Verlangt der
  Genehmigungsmodus des Benutzers oder der Basis eine Zustimmung zu jedem Plan, ist `approval_required`
  wahr und der Plan wartet: `plan_preview`, dann `plan_apply`. Ohne genehmigte Konvention lehnt das
  Werkzeug ab (`no_naming_convention`).
- **Ergebnis:** `{pattern, version, renames, left_aside, remaining, least_sure, plan_id,
  approval_required, state, job_id}`. `job_id` mit `job_status` verfolgen. Der Benutzer kann die
  Umbenennungen rückgängig machen.
- **Spezifikation (englisch):** [Policy tool](../developer/v2/specs/mcp-surface.md#policy-tool).

## Bündel und Register

### `bundle_candidates`

Dokumente gruppieren, die Kopien oder Versionen voneinander sein können oder vom selben Thema
handeln. Nichts wird als Tatsache gespeichert. Ohne `run_id` startet das Werkzeug eine Aufgabe; mit
`run_id` liefert es eine Seite von Gruppen, die sichersten zuerst.

- **Eingaben:** `run_id?`, `selection?`, `offset?`, `limit?` (Vorgabe 50), `kb?`.
- **Annotationen:** schreibend, idempotent. Eine Aufgabe ohne `run_id`.
- **Ergebnis:** `{job_id}` oder `{page}`.
- **Spezifikation (englisch):** [Bundle candidates and
  registers](../developer/v2/specs/mcp-surface.md#bundle-candidates-and-registers).

### `bundle_upsert`

Die Dokumente zu einem Thema festhalten: die Rolle jedes Mitglieds (`canonical`, `complementary`,
`superseded`, `duplicate`) und ihre Beziehungen, mit Zitaten als Beleg. Öffnet die Bündel-Ansicht
(`ui://tct/bundle`).

- **Eingaben:** `bundle_id?`, `subject?`, `synthesis?`, `members?`, `relations?`, `status?`
  (`proposed`, `validated` oder `rejected`), `source?`, `producer?`, `confidence?`, `reason?`,
  `kb?`.
- **Annotationen:** schreibend, idempotent. Öffnet eine Ansicht.
- **Benutzer:** `validated`, `rejected` oder `source: human` fragen den Benutzer in einem Formular.
- **Ergebnis:** `{bundle_id, created, changed, status, relations}`.
- **Spezifikation (englisch):** [Bundle tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `bundle_review`

Sobald die Bündel vorgeschlagen sind: die Sammelprüfung öffnen (`ui://tct/review`), in der der
Benutzer sie in einem Zug bestätigt. Die sichersten stehen zuerst.

- **Eingaben:** `offset?`, `limit?` (1 bis 200; Vorgabe 50), `kb?`.
- **Annotationen:** nur lesend, idempotent. Öffnet eine Ansicht.
- **Ergebnis:** `{batch_id, kind, total, rows, options}`.
- **Spezifikation (englisch):** [Bundle tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `contradiction_resolve`

Die Entscheidung des Benutzers über einen Widerspruch festhalten: welche Einheit bleibt (`winner`)
oder dass beide bleiben. Erst aufrufen, nachdem der Benutzer entschieden hat.

- **Eingaben:** `id`, `outcome` (`winner` oder `both_valid`), `justification`, `winner?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Benutzer:** Fragt den Benutzer immer in einem Formular.
- **Ergebnis:** `{id, outcome, winner, changed}`.
- **Spezifikation (englisch):** [Bundle tools](../developer/v2/specs/mcp-surface.md#bundle-tools).

### `kb_export`

Register schreiben, die aus den gespeicherten Daten entstehen: Entscheidungsprotokoll, Glossar,
Verzeichnis der Beteiligten, Chronologie (die Vorgabe), Index oder Manifest. Sie kommen nach
`.tct/notes/registers/`; eine von Hand bearbeitete Datei bleibt, wie sie ist. Mit `folder` ist das
Ergebnis ein Plan, den der Benutzer genehmigen muss. Mit `refresh` werden nur die schon geschriebenen
Register ergänzt: `added` zählt die Zeilen, die jedem fehlten; ein Register `edited`, oder `outdated` in einem
Ordner der Basis, bleibt dem Benutzer überlassen.

- **Eingaben:** `registers?`, `folder?`, `refresh?`, `rationale?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Ergebnis:** `{files, plan_id}`.
- **Spezifikation (englisch):** [Bundle candidates and
  registers](../developer/v2/specs/mcp-surface.md#bundle-candidates-and-registers).

## Wissen sichern

### `capitalise_list`

Die zu bewertenden Dokumente, mit dem, was die gespeicherten Daten über jedes sagen: dauerhafte
Wissenseinheiten, geltende Entscheidungen, Kopien, Nachfolger und was das Modell bereits
vorgeschlagen hat.

- **Eingaben:** `selection?`, `pending_only?`, `offset?`, `limit?` (Vorgabe 100), `kb?`.
- **Annotationen:** nur lesend, idempotent.
- **Ergebnis:** `{total, rows}`.
- **Spezifikation (englisch):** [Capitalisation
  tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_set`

Angeben, was jedes Dokument noch wert ist (0 bis 1), und in einem Satz, warum. Der Server leitet
daraus die Einstufung ab: `reference`, `useful`, `contextual` oder `no_value`. Ein Dokument mit
einer geltenden Entscheidung wird nie `no_value`. Nichts wird verschoben.

Das Modell stellt diese Fragen der Reihe nach und hört beim ersten Ja auf. Wird das Dokument wieder
geöffnet, oder belegt es eine Zusage oder eine Entscheidung (behalten, etwa 0,9 oder 0,6)? Ist seine
Phase vorbei und sein Ergebnis anderswo festgehalten, und es enthält Details, die es sonst nirgends
gibt (archivieren, etwa 0,35)? Enthält es nichts Eigenes (Papierkorb, etwa 0,05)?

- **Eingaben:** `items`, `model?`, `kb?`.
- **Annotationen:** schreibend, idempotent.
- **Benutzer:** Der Benutzer entscheidet in der Ansicht, die `capitalise_review` öffnet.
- **Ergebnis:** `{written, unchanged, guarded, dropped}`.
- **Spezifikation (englisch):** [Capitalisation
  tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_review`

Wenn der letzte Stapel festgehalten ist: die Prüfansicht öffnen (`ui://tct/review`), in der der
Benutzer entscheidet, was jedes Dokument wert ist. Ein Aufruf, dann `capitalise_plan`.

- **Eingaben:** `offset?`, `limit?` (1 bis 200; Vorgabe 50), `kb?`.
- **Annotationen:** nur lesend, idempotent. Öffnet eine Ansicht.
- **Ergebnis:** `{batch_id, kind, total, rows, options}`.
- **Spezifikation (englisch):** [Capitalisation
  tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

### `capitalise_plan`

Den Plan der vom Benutzer bestätigten Entscheidungen entwerfen: archivieren, was nur Kontext ist, in
den Papierkorb legen, was keinen Wert hat. Nichts ändert sich: Zeigen Sie ihn mit `plan_preview`.

- **Eingaben:** `rationale`, `kb?`.
- **Annotationen:** schreibend.
- **Ergebnis:** `{plan_id, title, state, revision, op_count, remaining, guarded}`.
- **Spezifikation (englisch):** [Capitalisation
  tools](../developer/v2/specs/mcp-surface.md#capitalisation-tools).

---

## Werkzeuge nur für Ansichten (`view_*`)

`view_plan`, `view_taxonomy`, `view_review`, `view_bundle`, `view_subgraph` und `view_dashboard`
bedienen die MCP-Apps-Ansichten, nicht das Modell. Jedes nimmt
`(view, id, action?, args?, token?, kb?)` und geht an den Kernbefehl `view.act`. Ihre `visibility`
ist `["app"]`, und der Server lässt sie in `tools/list` weg, wenn der Client MCP Apps nicht
unterstützt. Die `action` `load` (die Vorgabe) liefert die Daten der Ansicht und braucht kein Token.
Jede andere Aktion braucht das Token der Ansicht. Siehe [MCP
Apps](../developer/v2/specs/mcp-surface.md#mcp-apps) (englisch).

## Ressourcen {#resources}

Alle Ressourcen liefern JSON für die Standardbasis. Ein Client, der sie nicht lesen kann, ruft
`kb_read` auf (oder `kb_status`, `kb_log`, `doc_get`, `doc_text` und `job_status`). `{doc}` ist die
Kennung eines Dokuments oder ein Pfad relativ zur Basis.

| URI | Inhalt |
|---|---|
| `tct://kb/status` | Zustand der Basis, wie `kb_status`. Abonnierbar: Eine Nachricht kommt, wenn eine Aufgabe endet oder die Überwachung eine Änderung auf der Platte sieht. |
| `tct://kb/log` | Der jüngste Verlauf. |
| `tct://kb/memory` | Das Gedächtnis der Basis (`.tct/memory.md`): `{text, chars}`. |
| `tct://kb/profile` | Die Profilansicht: Dokumenttypen, zu füllende Felder, Konzepttypen, Rollen, Typen von Wissenseinheiten, Leittext. |
| `tct://kb/glossary` | Bestätigte Konzepte und ihre Aliasnamen. |
| `tct://kb/readme` | Der Steckbrief der Basis. |
| `tct://kb/taxonomy` | Die neueste Version des Ablageplans, mit Dokumentzahlen und Abweichungen von der Platte. |
| `tct://kb/policy` | Der Genehmigungsmodus, die geltende Richtlinie (sonst die neueste) und die Versionen. |
| `tct://kb/check` | Der Gesundheitscheck: ein Befund je Art. |
| `tct://doc/{doc}` | Der Datensatz eines Dokuments, wie `doc_get`. |
| `tct://doc/{doc}/text` | Der extrahierte Text, wie `doc_text` (von der Richtlinie geprüft). |
| `tct://concept/{concept}` | Ein Konzept; ein zusammengeführtes Konzept antwortet mit dem, in das es überging. |
| `tct://bundle/{bundle_id}` | Ein Bündel. |
| `tct://job/{job_id}` | Eine Aufgabe, wie `job_status`. |
| `ui://tct/plan`, `ui://tct/taxonomy`, `ui://tct/review`, `ui://tct/bundle`, `ui://tct/subgraph`, `ui://tct/dashboard` | Die MCP-Apps-Ansichten. |

Einzelheiten (englisch): [Resources](../developer/v2/specs/mcp-surface.md#resources-tct).

## Prompts

Die Kennungen der Prompts sind englisch und in jeder Sprache gleich. Titel, Beschreibung und Text
gibt es auf Englisch, Französisch und Deutsch. Die Sprache wird beim Start des Servers gewählt:
`tct mcp --lang`, sonst `lang` in der `.tct/kb.toml` der Basis, sonst `language` in der
Benutzerkonfiguration, sonst Englisch. Jeder Prompt nimmt ein optionales Argument `instructions`.

| Id | Titel (en / fr / de) | Skill |
|---|---|---|
| `discover` | Discover the knowledge base / Découvrir la base / Wissensbasis erkunden | `tct-discover` |
| `ask` | Ask the knowledge base / Interroger la base / Wissensbasis befragen | `tct-dialogue` |
| `taxonomy` | Build a classification plan / Construire un plan de classement / Ablageplan erstellen | `tct-taxonomy` |
| `ventilate` | File new documents / Ventiler les nouveaux fichiers / Neue Dateien einordnen | `tct-ventilate` |
| `bundles` | Group related documents / Constituer des bundles / Dokumente bündeln | `tct-bundles` |
| `capitalise` | Capitalise knowledge / Capitaliser / Wissen sichern | `tct-capitalise` |
| `check` | Health check / Bilan de santé / Gesundheitscheck | `tct-check` |
| `profile` | Prepare a profile / Préparer un profil / Ein Profil vorbereiten | `tct-profile` |

`ask` nimmt auch `question`. Einzelheiten (englisch):
[Prompts](../developer/v2/specs/mcp-surface.md#prompts).

## Skills

Die Skills liegen im Paket (`telcontar/plugin/skills/`, Format Agent Skills). `tct install` kopiert
sie in die Assistenten, die einen Skill-Ordner haben. Ein Test prüft, dass jeder Skill nur
vorhandene Werkzeuge nennt.

| Skill | Ablauf |
|---|---|
| `tct-analyse-document` | Dokumente analysieren: die Felder des Profils, in der Tiefe `L2` oder `L3`. |
| `tct-discover` | An einer kleinen Stichprobe erkunden, wovon eine Basis handelt; ihren Steckbrief schreiben. |
| `tct-dialogue` | Eine Frage aus dem Graphen und den Textstellen beantworten, mit Quellen. |
| `tct-taxonomy` | Den Ablageplan mit dem Benutzer aufbauen, dann vorschlagen, wohin jedes Dokument gehört. |
| `tct-ventilate` | Dokumente in den Ablageplan einordnen. |
| `tct-bundles` | Die Dokumente zu einem Thema sammeln; Versionen, Kopien und Widersprüche sichtbar machen. |
| `tct-capitalise` | Angeben, was jedes Dokument noch wert ist, sein Wissen bewahren, den Rest beiseitelegen. |
| `tct-check` | Gesundheitscheck: Duplikate, alte Versionen, Widersprüche, Ablage, Namen. |
| `tct-profile` | Ein Profil vorbereiten, das zur Basis passt; der Benutzer speichert es in der App. |
| `tct-help` | Sagen, wo eine Aktion zu finden ist, in der App oder im Terminal. |
