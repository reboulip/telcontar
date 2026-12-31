# Abläufe

Ein **Ablauf** ist eine Arbeit mit einer Basis: sie verstehen, sie befragen, sie ordnen, sie aufräumen. Jeder Ablauf hat einen **Prompt** (zum
Starten), einen **Skill** (das Vorgehen des Modells) und **Werkzeuge** (zum Handeln). Sie starten einen:

- in Ihrem KI-Assistenten: Bitten Sie in eigenen Worten, oder starten Sie den Prompt (in Claude Code ein Befehl wie
  `/mcp__telcontar__discover`);
- in der App: **Gespräche** (oder ein Ablauf in der **Übersicht**), den Ablauf wählen, dann **Senden** (mit dem eingebauten Assistenten). Eigene Worte sind
  möglich; nötig sind sie nur für eine Frage. Strg+Eingabe (Cmd+Eingabe auf einem Mac) sendet ebenfalls;
- einige auch über die Befehlszeile oder das Rechtsklick-Menü von Windows.

Jeder Ablauf liest zuerst Steckbrief, Zustand und Gedächtnis der Basis. Jede Änderung an Dateien geht durch einen
[Plan](how-it-works.md#plans).

| Ablauf | Prompt | Skill | Befehlszeile |
|---|---|---|---|
| [Erkundung](#discovery) | `discover` | `tct-discover` | `tct sample` |
| [Gespräche](#dialogue) | `ask` | `tct-dialogue` | — |
| [Ablageplan](#taxonomy) | `taxonomy` | `tct-taxonomy` | `tct taxonomy show`, `tct taxonomy validate` |
| [Ablage](#ventilation) | `ventilate` | `tct-ventilate` | `tct ventilate` |
| [Gruppen](#bundles) | `bundles` | `tct-bundles` | `tct contradictions` |
| [Bewertung](#capitalisation) | `capitalise` | `tct-capitalise` | — |
| [Kopien und Zustandsprüfung](#duplicates-and-health-check) | `check` | `tct-check` | `tct duplicates`, `tct check` |
| [Profil](#prepare-profile) | `profile` | `tct-profile` | — |

Die Analyse hat einen eigenen Skill, `tct-analyse-document`: Die anderen Abläufe nutzen ihn, wenn ein Dokument eine höhere
[Wissensstufe](how-it-works.md#knowledge-levels) braucht. `tct analyze` bereitet sie vor.

In der App öffnen Sie die **Übersicht**, dann **Dokumente analysieren**. Wählen Sie, wie viel gelesen wird,
dann **Schätzung ansehen**. Vor **Starten** wird nichts gesendet. Die Analyse hält beim Doppelten der
Schätzung von selbst an und läuft weiter, wenn Sie die Seite verlassen.

---

## Erkundung {#discovery}

**Ziel:** wissen, worum es in einem unbekannten Ordner geht, und dabei so wenig wie möglich lesen.

1. Telcontar nimmt ohne Modell auf: Ordner, Typen, Zeiträume, Kopien, Dateieigenschaften (`tct stats`).
2. Das Modell schlägt ein erstes Bild vor: Thema, Zweck, Zeitraum, Beteiligte, Rolle jedes Bereichs.
3. Sie bestätigen, berichtigen oder lenken.
4. Telcontar wählt eine überlegte Stichprobe: ein Dokument je Bereich, Schlüsseldokumente, Ausreißer. Als Vorgabe 10 % der Dokumente,
   höchstens 30 je Runde (`[discovery]` in `kb.toml`).
5. Das Modell liest die Stichprobe und bestätigt oder verwirft seine Annahmen.

Die Runden gehen weiter, bis jeder Bereich ein gelesenes Dokument hat, die Annahmen eine Runde lang halten und Sie zustimmen. Das Ergebnis ist
der **Steckbrief** der Basis, in einem markierten Block der `README.md` an der Wurzel. Eine Sitzung kann später weitergehen.

Der Steckbrief sagt einer Person oder einem Assistenten, die den Ordner öffnen, wie er zu nutzen ist: wozu er dient, wo was zu finden ist, maßgebliche
Dokumente, Namen und Ablage, worauf zu achten ist, wichtige Begriffe, Personen und Organisationen. Sie bestätigen ihn Teil für Teil, in der Ansicht, die
der Assistent öffnet, oder in der App unter **Prüfungen**, **Was diese Basis ist**: einen Teil **Annehmen**, oder **Kommentieren**, was unklar oder falsch
ist. Ihr Kommentar steht nicht in `README.md`; bitten Sie den Assistenten, die Basis erneut zu entdecken, und er schreibt diesen Teil neu. telcontar 2.3
oder älter kann eine Basis, deren Steckbrief diese Teile hat, nicht lesen.

Unter Windows macht **Telcontar → Diesen Ordner erkunden** (Rechtsklick) den Ordner bei Bedarf zur Basis, scannt ihn und öffnet die Gespräche der App
mit diesem Ablauf.

## Gespräche {#dialogue}

**Ziel:** die Basis in eigenen Worten befragen und Antworten mit Quellen bekommen.

Das Modell verbindet Ihre Frage mit Konzepten, Personen und Zeiträumen, folgt dem Wissensgraphen und liest die nötigen Passagen. Jede Antwort nennt
ihre Dokumente und Passagen und zeigt Zweifel und Widersprüche. Ein Dokument, das ein neueres ersetzt hat, gilt nie als aktuell.

- In einem Assistenten mit MCP Apps, oder in der App, kann die Antwort einen **Teilgraphen** öffnen: die genannten Punkte und ihre Nachbarn. Ein
  Klick öffnet die Karte oder die Passage.
- Auf Wunsch legt das Modell eine Notiz in `.tct/notes/` ab, ergänzt `.tct/memory.md` um eine dauerhafte Anweisung oder notiert eine Berichtigung
  („dieses Dokument ist veraltet“).

## Ablageplan {#taxonomy}

**Ziel:** mit dem Modell einen Ablageplan bauen, Ebene für Ebene, und ihn dann sicher anwenden.

1. Wenn Sie wollen, Vorgaben: die Logik (Prozess, Projekt, Typ, Zeitraum), die Tiefe, die Schreibweisen.
2. Das Modell schlägt eine erste Ebene vor, aus dem, was telcontar schon weiß, oder aus einer Vorlage des Profils. Jede Kategorie hat eine
   Beschreibung, Merkmale, eine Anzahl und Beispiele.
3. Sie benennen um, führen zusammen, teilen, fügen hinzu oder entfernen. **Ablageplan** in der App zeigt den Baum mit seinen Zahlen.
4. Große oder gemischte Kategorien bekommen eine zweite Ebene, und so weiter.
5. Sie **bestätigen** den Ablageplan (auf der Seite, in einem Formular, oder `tct taxonomy validate`). Damit gelten auch seine Regeln: Von da an
   laufen sichere Ablagen ohne Frage ([Zustimmung und Regeln](approval-policy.md)).
6. Das Modell schlägt den Platz jedes Dokuments vor. Die Vorschau des Plans ist die Probe; Sie stimmen zu, und er wird angewendet und im Journal
   vermerkt.

Eine Kategorie ist als Vorgabe ein Ordner. Sie kann auch nur ein Etikett am Dokument sein, ohne Verschieben. Ablagepläne haben Versionen in
`.tct/taxonomy/`; `tct taxonomy show` nennt die Kategorien mit ihren Dokumenten.

## Ablage {#ventilation}

**Ziel:** neue oder noch nicht analysierte Dokumente zu den geringsten Kosten in den Ablageplan einordnen.

Ein Dokument ist fertig, sobald eine Stufe sicher genug ist:

| Stufe | Mittel | Kosten |
|---|---|---|
| 1 Regeln | Namensmuster, Endung, Ordner, Dateieigenschaften | keine |
| 2 Nachbarn | ähnliche Namen, Titel und Inhalte unter abgelegten Dokumenten | keine, lokal |
| 3 Lokaler Sortierer | ein lokales Modell, eine Wahl je Ebene (einzuschalten: `classify = "local"`) | sehr gering |
| 4 Modell | ein Auszug, dann der ganze Text, über einen Assistenten | hoch |
| 5 Sie | die **Stapelprüfung**, für den Rest | Ihre Zeit |

```bash
tct ventilate                 # lokale Stufen; wendet den Plan an, wenn er keine Zustimmung braucht
tct ventilate --llm           # fragt auch den eingebauten Assistenten zu den offenen Dokumenten
tct ventilate --calibrate     # misst jede Stufe an den Ablagen, die Sie gewählt haben
```

`tct ventilate` stimmt nie zu. Mit [Regeln](approval-policy.md#the-policy) läuft ein Plan sicherer Ablagen allein. Sonst endet der Befehl mit der Id
des Plans, und der Plan wartet auf Sie. Er nennt die Operationen, die Sie prüfen sollten, und den Befehl `tct undo`. Ein Plan fasst höchstens 10.000
Operationen: Starten Sie den Befehl auf einer größeren Basis nach jedem Plan neu.

**Namen.** Mit einer genehmigten [Namensregel](approval-policy.md#rename-by-a-convention) benennt der Plan auch
jedes Dokument um, das er ablegt, und die neuen, die er noch nicht ablegen kann. Ein Dokument mit fehlendem oder unsicherem Feld wird abgelegt und behält
seinen Namen. Im Plan ist ein verschobenes und umbenanntes Dokument eine Zeile. Nehmen Sie es heraus, entfallen
Verschiebung, Kategorie und neuer Name zusammen; schicken Sie es in einen anderen Ordner, behält es den neuen
Namen. Der Befehl zählt beides („12 moves, 9 renames“). Für die ganze Basis nehmen Sie `tct rename` oder
**Namenskonvention anwenden** in der Übersicht der App.

**Register.** Danach sieht `tct ventilate` die [Register](#registers) an, die Sie schon exportiert haben, und ergänzt, was
die neuen Dokumente bringen. Der Befehl nennt die, die er Ihnen überlässt: von Ihnen geänderte und solche in einem
Ordner der Basis. Er sagt auch, wie viele neue Dokumente nicht analysiert sind: Nur eine Analyse füllt die Namen und
die Register.

**Die Eichung** vergleicht jede Stufe mit den Ablagen, die Sie gewählt haben. Die Schwelle einer Stufe wird die niedrigste Sicherheit, ab der sie in
mindestens 95 von 100 Fällen recht hat, bei mindestens 20 Fällen.

Mit einem Assistenten öffnet sich die Prüfung einmal je Lauf, nach dem letzten Stapel der Vorschläge. In der
App hat die Seite eines angewendeten Plans eine Schaltfläche **Rückgängig**.

**In der Prüfung** ist in jeder Zeile der vorgeschlagene Ordner gewählt. Haken Sie die Zeilen an, denen Sie zustimmen,
oder wählen Sie einen anderen Ordner, was die Zeile auch anhakt; eine Gruppe hat eine eigene Liste für alle ihre
Zeilen. Gespeichert wird erst mit der Schaltfläche unten (**12 Einordnungen bestätigen**). Hat sich ein Vorschlag
inzwischen geändert, sagt die Seite, wie viele Entscheidungen nicht gespeichert wurden. Die Prüfung der Bewertung und
der Gruppen geht ebenso.

Unter Windows scannt **Telcontar → Neue Dateien ablegen** (Rechtsklick) die Basis und startet die lokalen Stufen für diesen Ordner. Wartet ein Plan auf
Sie, öffnet sich die App bei den Plänen.

## Gruppen {#bundles}

**Ziel:** die Dokumente zu einem Thema zusammenbringen, ihre Beziehungen nennen und nur sichtbar lassen, was zählt.

1. Telcontar findet ohne Modell Kandidaten: gleiche Dateien, fast gleiche Texte, Namensfamilien (`v1`, `v2`, `final`, Daten), Gruppen im Graphen und
   Wissenseinheiten, die sich widersprechen könnten.
2. Das Modell beurteilt jede Gruppe: das Thema und die Beziehung jedes Paars (Kopie, Fassung, ersetzt, ergänzt, widerspricht), mit Belegen.
3. Jedes Mitglied bekommt eine Rolle: `canonical` (die Referenz), `complementary`, `superseded` oder `duplicate`.
4. Sie bestätigen die Gruppe oder lehnen sie ab, ändern Rollen und lösen jeden Widerspruch (`tct contradictions` nennt sie;
   `tct contradictions resolve` löst einen).
5. Ein Plan führt die Rollen aus: Kopien kommen in den Papierkorb, ersetzte Dokumente nach `_archive/`.

Bestätigen, Ablehnen und Lösen sind Ihre Sache. Bestätigen Sie eine Gruppe in ihrer Ansicht oder in der Stapelprüfung, werden ihre Dateien sofort
verschoben; die Seite sagt vor dem Klick, wie viele, und in der App folgt eine Schaltfläche **Rückgängig**. Eine Datei, die eine andere Gruppe behält,
bleibt. Der Plan braucht
[keine weitere Zustimmung](approval-policy.md#plans-that-carry-out-your-own-decisions), außer im Modus `always` oder wenn sich ein Mitglied seither
geändert hat: Dann wartet er bei den Plänen.

Eine durch ein Formular im Gespräch bestätigte Gruppe verschiebt von selbst nichts: Der Assistent macht dann den Plan. Eine früher bestätigte Gruppe bewegt
sich auch nicht von selbst: Öffnen Sie in der App **Prüfungen**, dann **Zusammengehörige Dokumente**, drücken Sie bei der Gruppe **Vergleichen** und dann
**Dateien verschieben**.

## Bewertung (Capitalisation) {#capitalisation}

**Ziel:** entscheiden, was jedes Dokument noch wert ist, sein Wissen behalten und den Rest beiseitelegen.

Der Wert eines Dokuments liegt in seinen Wissenseinheiten: Die Entscheidungen einer Sitzung können ihre Präsentation überleben. Das Modell zieht sie
heraus und nennt je Dokument einen Wert und einen Grund. Es stellt diese Fragen der Reihe nach und hört beim ersten Ja auf:

1. Wird das Dokument im Alltag wieder geöffnet, oder belegt es eine Zusage oder eine Entscheidung? Behalten: ein Wert von etwa 0,9 (Referenz) oder
   0,6 (nützlich).
2. Ist seine Phase vorbei und sein Ergebnis anderswo festgehalten, und es enthält Details, die es sonst nirgends gibt (eine Berechnung, eine alte
   Fassung, ein Austausch, Rohnotizen)? Archivieren: etwa 0,35.
3. Enthält es nichts Eigenes (eine überzählige Kopie, eine leere Datei, einen Export, den man neu erzeugen kann)? In den Papierkorb: etwa 0,05.

Im Zweifel zwischen 2 und 3 archiviert es. Die Schwellen des Profils machen aus dem Wert eine Bestimmung:

| Bestimmung | Plan |
|---|---|
| Referenz | bleibt |
| nützlich | bleibt |
| Kontext | kommt nach `_archive/<alter Ordner>/`; seine Wissenseinheiten bleiben in der Basis |
| ohne Wert | kommt in den Papierkorb |

Sie entscheiden in der **Stapelprüfung**. Der Plan nutzt nur Ihre Wahl. Ein Dokument mit einer gültigen Entscheidung wird nie für den Papierkorb
vorgeschlagen.

## Kopien und Zustandsprüfung {#duplicates-and-health-check}

**Kopien.** `tct duplicates` nennt die gleichen Dateien, eine Gruppe je Inhalt, und markiert die zu behaltende mit „(keep)“. Es bevorzugt einen Namen,
der nicht nach Kopie aussieht („Copie de x“ und „x (2)“ verlieren), dann den Ordner mit den meisten Dokumenten, dann die älteste Datei. Der Prompt `check`
entwirft einen Plan, der die anderen Kopien in den Papierkorb legt. Sie stimmen zu; `tct undo` holt sie zurück.

**Zustandsprüfung.** `tct check` (oder der Prompt `check`, oder die Ressource `tct://kb/check`) antwortet, ohne einen Inhalt neu zu lesen. Es ändert nichts.

| Befund | Hilfe |
|---|---|
| Dokumente, deren Text nicht gelesen werden konnte | [Dokumente zum Selbstlesen](#documents-to-read), in der App |
| Kopien | `tct duplicates`, der Prompt `check` |
| ersetzte Dokumente außerhalb eines Archivordners | der Ablauf `bundles` |
| offene Widersprüche, die ändern, welches Dokument zu lesen ist | `bundles`, `tct contradictions` |
| Dokumente außerhalb des Ablageplans | `ventilate` |
| Pfade über 260 Zeichen (oder 400 in der Basis) | — |
| Namen, die nicht überall gehen oder der Schreibweise nicht folgen | der Prompt `check` oder [`tct rename`](approval-policy.md#rename-by-a-convention), für die Namensregel |
| Ordner mit geringer Verlässlichkeit | die Analyse (`tct analyze`) |

**In der App.** Beim Öffnen einer Basis nennt die **Übersicht** in einer Zeile, was die Zustandsprüfung seit dem letzten
Mal neu gefunden hat, zum Beispiel „Neu in dieser Basis:“ mit der Zahl der Duplikate. Ein Klick auf einen Teil führt
dorthin, wo er erledigt wird. Jedes ist nur einmal neu; `tct check` nennt weiterhin alles. Das Öffnen startet keinen
Scan: Vor dem ersten Scan bleibt die Zeile leer.

**Namen.** Der Assistent schlägt eine Namensregel vor, keine Liste von Umbenennungen. Sie sehen Beispiele
und stimmen zu oder verlangen eine andere Form; dann laufen die Umbenennungen sofort. Siehe
[Nach einer Namensregel umbenennen](approval-policy.md#rename-by-a-convention).

## Dokumente zum Selbstlesen {#documents-to-read}

Manche Dokumente kann telcontar nicht gut lesen: einen Scan, eine geschützte oder beschädigte Datei oder ein Dokument, das es nur zum Teil kennt.
Öffnen Sie in der App **Prüfungen**, dann **Dokumente zum Selbstlesen**.

Die Dokumente kommen einzeln, zuerst die, die nicht gelesen werden konnten, jedes mit seinem Grund. **Datei öffnen** zeigt es in der Anwendung, die
Ihr Computer dafür hat (telcontar öffnet nie ein Programm oder ein Skript). Sagen Sie in den Feldern, was es ist, dann **Speichern und weiter** oder
**Überspringen**.

Jedes Feld mit einem Wert wird als Ihre Antwort gespeichert, auch die von telcontar ausgefüllten: Prüfen Sie sie zuerst. Ihre Antwort geht vor dem,
was ein Modell liest. Hat jedes als „nötig“ markierte Feld einen Wert, steht das Dokument beim nächsten Öffnen nicht mehr in der Liste.

## Ein Profil vorbereiten {#prepare-profile}

**Ziel:** Dokumenttypen und Felder, die zu Ihren Dokumenten passen.

Der Assistent liest den Steckbrief und eine kleine Stichprobe und entwirft ein [Profil](profiles.md). Speichern können
nur Sie: siehe [Ein Profil mit dem Assistenten vorbereiten](profiles.md#prepare-with-assistant).

## Register {#registers}

`tct export` schreibt vier Register aus dem Gedächtnis der Basis, ohne Modell: **Entscheidungen**, **Glossar** (bestätigte Konzepte), **Beteiligte** und
**Zeitfolge**, auf Wunsch auch `INDEX.md` und `manifest.json`. Sie kommen nach `.tct/notes/registers/`; mit `--to <ordner>` kommen sie durch einen Plan in
die Basis. Eine Datei, die Sie von Hand geändert haben, wird nie ersetzt.
