# So funktioniert es

Telcontar verwaltet einen Ordner mit Dokumenten, der Ihrer bleibt: Explorer, Office und Ihr Synchronisierungsprogramm arbeiten weiter
damit. Telcontar legt ein Gedächtnis neben die Dokumente und gibt Ihnen einen Weg, den Ordner unter Ihrer Kontrolle zu ändern.

## Basen

Eine **Basis** ist ein Ordner, den telcontar verwaltet. `tct init` (oder der Einrichtungsassistent, oder die App) legt eine an. Ihr
Gedächtnis ist der Ordner `.tct/` an ihrer Wurzel:

```text
<Ihr Ordner>/
├── README.md        der Steckbrief, in einem markierten Block (von der Erkundung geschrieben)
├── .tctignore       freiwillige Ausschlüsse, Schreibweise von .gitignore
├── _archive/        von der Bewertung beiseitegelegte Dokumente, unter ihren alten Ordnern
└── .tct/
    ├── kb.toml      Identität und Einstellungen der Basis
    ├── memory.md    dauerhafte Anweisungen und Entscheidungen, in Markdown
    ├── profile.md   freiwillig: das eigene Profil der Basis
    ├── records/     was telcontar weiß: Dokumente, Felder, Graph, Wissenseinheiten
    ├── taxonomy/    die Ablagepläne, nach Versionen
    ├── policy/      die Regeln der Zustimmung, nach Versionen
    ├── plans/       eine Datei je Plan
    ├── journal/     die Geschichte der Basis und das Rücknahme-Journal
    ├── notes/       Notizen und ausgegebene Register
    └── bin/         der Papierkorb
```

Was **teuer oder entschieden** ist (Analysen, Ihre Bestätigungen, Ablagepläne, Regeln, das Journal), ist Text in `.tct/`. Es reist mit,
wenn Sie den Ordner kopieren oder synchronisieren. Was sich **neu berechnen** lässt (Suchindex, Wissensgraph, Textspeicher), liegt in Ihrem
[Datenordner](../getting-started/configuration.md#the-data-folder) und wird bei Bedarf neu gebaut.

Telcontar schreibt nie in Ihre Dokumente. Ihre Metadaten liegen in `.tct/`.

## Scans

`tct scan` nimmt den Bestand auf. Zu jeder Datei notiert es Pfad, Größe, Daten und eine Prüfsumme des Inhalts. Die Prüfsumme ist die
Identität des Dokuments: Telcontar folgt also einer Datei, die Sie verschieben oder umbenennen. Jede Datei hat dann einen Zustand:

| Zustand | Bedeutung |
|---|---|
| `new` | zum ersten Mal gesehen |
| `unchanged` | gleicher Pfad, gleicher Inhalt |
| `modified` | gleicher Pfad, neuer Inhalt: eine neue Fassung |
| `moved` | gleicher Inhalt, anderer Pfad |
| `missing` | bekannt, aber nicht mehr auf der Platte |
| `ignored` | durch `.tctignore` ausgeschlossen |
| `duplicate` | gleicher Inhalt an mehreren Orten (zusätzlich zu den anderen Zuständen) |

Der lokale Dienst beobachtet Ihre offenen Basen und scannt nach einer Änderung neu. `tct status` zeigt das Ergebnis; `tct diff <datum>`
nennt, was sich seit einem Datum geändert hat.

## Wissensstufen {#knowledge-levels}

Jedes Dokument hat auch eine **Wissensstufe**: was telcontar über es weiß.

| Stufe | Was telcontar weiß | Kosten |
|---|---|---|
| `L0` erfasst | Pfad, Größe, Daten, Prüfsumme | keine |
| `L1` vorgeprüft | was Name, Ordner und Dateieigenschaften sagen (Office-Autor, PDF-Titel, Daten) | keine, lokal |
| `L2` überflogen | Typ, Datum, Titel, kurze Zusammenfassung, aus einem Auszug | gering |
| `L3` analysiert | volle Karte, Entitäten, Konzepte, Wissenseinheiten, aus dem ganzen Text | hoch |
| `L4` bestätigt | die Pflichtfelder, von Ihnen bestätigt | Ihre Zeit |

Ein Scan bringt jedes Dokument ohne Kosten auf `L1`. Nur Dokumente, die es brauchen, steigen höher: `tct analyze` bereitet eine Analyse für
ein Modell vor und zeigt zuerst die Schätzung.

**Herkunft.** Jedes Feld sagt, woher sein Wert kommt (Dateiname, Auszug, ganzer Text, lokales Modell, Sie) und wie sicher er ist. Ein Modell
überschreibt nie einen Wert von Ihnen: Sein anderer Wert bleibt als Vorschlag daneben.

**Marken** zeigen, was Aufmerksamkeit braucht, auf jeder Stufe:

| Marke | Bedeutung |
|---|---|
| `stale` | Inhalt, Profil oder Ablageplan haben sich geändert, seit das Feld entstand |
| `failed` | Auslesen oder Analyse war unmöglich (verschlüsselt, beschädigt …) |
| `excluded` | Sie haben das Dokument von der Analyse ausgenommen |
| `quarantined` | für eine Entscheidung vorgemerkt; die Datei bleibt, wo sie ist |
| `trashed` | ein Plan hat die Datei in den Papierkorb gelegt |

## Wissen

Über die Felder hinaus baut telcontar einen **Wissensgraphen**: Dokumente, Personen und Organisationen, Fachbegriffe mit ihren anderen Namen
und **Wissenseinheiten** (eine Entscheidung, eine Anforderung, eine Lehre …) mit der Passage, aus der sie stammen. Wenn zwei Einheiten sich
nicht vertragen, notiert telcontar einen **Widerspruch**; nur Sie lösen ihn (`tct contradictions`). Ein Dokument, das ein anderes ersetzt hat,
ist so markiert, und der Dialog nennt es nie als gültig.

`search` (ein MCP-Werkzeug) findet Dokumente, Passagen, Konzepte, Personen und Wissenseinheiten im lokalen Index.

## Pläne {#plans}

Telcontar ändert Ihren Ordner nur durch einen **Plan**: eine Liste von Operationen aus `move`, `rename`, `mkdir`, `trash`, `archive` (in einen
Archivordner), `quarantine` (nur eine Marke), `write_file` (eine neue Datei, nie über eine vorhandene) und `set_category`.

1. Ein Modell (oder ein Befehl) entwirft den Plan.
2. Die **Vorschau** spielt ihn durch und prüft ihn: doppelte Namen, zu lange Pfade für Windows oder SharePoint, verbotene Zeichen, leer
   gewordene Ordner, markierte Dokumente.
3. Sie **stimmen zu**, außer Ihr Modus oder Ihre Regeln lassen ihn laufen ([Zustimmung und Regeln](approval-policy.md)).
4. Telcontar **wendet ihn an** und schreibt jeden Schritt vor dem nächsten ins Rücknahme-Journal. Ein Plan, der auf halbem Weg stehen blieb,
   macht dort weiter, wenn Sie ihn erneut anwenden.
5. Sie können ihn **zurücknehmen**: `tct undo`, das Journal der App, oder die Seite des angewendeten Plans in der App. Dateien kehren zurück; ein inzwischen vergebener Name bekommt eine
   Nummer.

Zwei Regeln gelten für jede Operation:

- **Nie überschreiben.** Ein vergebener Name bekommt eine Nummer (`bericht (2).docx`), oder die Operation entfällt.
- **Nie löschen.** Eine entfernte Datei kommt in den Papierkorb.

## Der Papierkorb

Der Papierkorb ist `.tct/bin/` in der Basis. Was ein Plan entfernt, kommt nach `.tct/bin/<id des plans>/`, unter dem alten Pfad.

| Befehl | Wirkung |
|---|---|
| `tct restore --list` | nennt die Stapel im Papierkorb |
| `tct restore <stapel>` | legt einen Stapel (oder einen einzelnen `--path`) an seinen Ort zurück |
| `tct purge <stapel>` oder `tct purge --older-than-days 30` | löscht Stapel endgültig, nach einer Frage |

Liegen Dateien seit mehr als 60 Tagen im Papierkorb, sagt es die **Übersicht** der App. **Leeren…** fragt Sie zuerst und löscht sie dann
endgültig. Die Frist ändern oder die Erinnerung abschalten können Sie in den **Einstellungen** der App. Von selbst wird nichts gelöscht.

Diese beiden Wege, von Ihnen im Terminal oder in der App ausgelöst, sind das einzige Löschen von Dokumenten in telcontar. Kein KI-Werkzeug kann
zurücknehmen, wiederherstellen oder endgültig löschen.

## Wer entscheidet

Das Modell schlägt vor; Sie entscheiden. Manches braucht **Sie**, im Terminal, in der App, oder in einem Formular oder einer Seite, die Ihr
Assistent zeigt: einem Plan zustimmen oder ihn ablehnen, zurücknehmen, wiederherstellen, endgültig löschen, einen Ablageplan oder Regeln
bestätigen, den Stand eines Dokuments bestätigen, einen Widerspruch lösen.

Ein Modell darf Vertrauen immer senken (ein Dokument ausnehmen, einen gelesenen Wert schreiben). Um es zu heben (ein Wert als Ihrer, eine
Bestätigung), braucht es Ihre Antwort: in einem Formular, oder aus dem, was Sie gerade gesagt haben. Der eingebaute Assistent, ohne Person
gestartet, kann das nie.

## Der lokale Dienst

Ein einziger lokaler Dienst (*daemon*) bedient Befehlszeile, App und jeden Assistenten. Ihm gehören die Basen: ein Schreiber je Basis, also
schreiben zwei Clients nie zugleich.

- Er startet, wenn ein Client ihn braucht, und endet nach 15 Minuten ohne Client und Aufgabe (`[daemon] idle_timeout`). Ein offenes Fenster der App zählt
  als Client: Die App läuft nicht ab, solange sie offen ist, und die Ruhezeit des Computers zählt nicht.
- Lange Arbeit (Scan, Analyse, Anwenden eines Plans) ist eine **Aufgabe**. Eine unterbrochene Aufgabe geht weiter, wenn ihre Basis wieder
  offen ist und ihre Art das kann (ein Scan kann es).
- Er hat keinen Netzwerkanschluss. Clients erreichen ihn über eine benannte Pipe (Windows) oder einen Unix-Socket, die nur Ihr Konto öffnen
  kann.
- App und Seiten kommen von `127.0.0.1`, auf einem zufälligen Port, mit einem Token im Link.

`tct daemon --status` zeigt ihn; `tct daemon --stop` beendet ihn.

## Was telcontar für Sie schreibt

| Ergebnis | Wo | Durch |
|---|---|---|
| Steckbrief | `README.md` an der Wurzel, in einem markierten Block | die Erkundung |
| Notizen | `.tct/notes/<name>.md` | den Dialog, auf Wunsch |
| Gedächtnis | `.tct/memory.md` (wird nur ergänzt) | dauerhafte Anweisungen von Ihnen |
| Register: Entscheidungen, Glossar, Beteiligte, Zeitfolge, `INDEX.md`, `manifest.json` | `.tct/notes/registers/`, oder ein Ordner der Basis durch einen Plan | `tct export` |

Eine Datei, die Sie von Hand geändert haben, überschreibt keine Ausgabe: Telcontar meldet sie als `edited` und lässt sie.

## Der eingebaute Assistent {#the-built-in-runtime}

Wenn Sie keinen KI-Assistenten haben, bringt telcontar einen mit: einen Agenten im lokalen Dienst, mit Ihrem Modelldienst und Ihrem Schlüssel. Er
sieht nur die Werkzeuge von telcontar (kein Terminal, kein Dateizugriff) und hat nicht mehr Rechte als ein anderer.

- Der Bereich **Gespräche** der App spricht mit ihm, für jeden Ablauf. Er behält Ihre Gespräche auf diesem Computer: Sie können eines wieder aufnehmen.
- `tct analyze --run` und `tct ventilate --llm` starten ihn ohne Gespräch, ein Dokument nach dem anderen. Sie zeigen die Schätzung und fragen
  zuerst (`--yes` für eine geplante Aufgabe). Ein Lauf endet beim Doppelten der Schätzung, oder beim `cap_tokens` der Basis.
- Begrenzt Ihr Modelldienst die Rate der Anfragen, wartet telcontar und versucht es noch einmal (bis zu fünf Minuten je Anfrage), und die App sagt es;
  Sie können auf **Anhalten** drücken. Hält die Grenze an, machen Sie später weiter: Im Gespräch sagen Sie „weiter“, eine Analyse starten Sie erneut.
