# Telcontar

Telcontar hilft einem KI-Assistenten, einen Ordner mit Dokumenten auf Ihrem eigenen Computer zu verstehen,
zu befragen und zu ordnen. Es ist ein **MCP-Server**: Der Assistent, den Sie schon nutzen, ruft ihn auf, um
den Ordner zu scannen, Dokumente zu analysieren, mit Quellen zu antworten und eine bessere Ablage
vorzuschlagen. Was telcontar lernt, bleibt in einem Ordner `.tct/` neben Ihren Dokumenten.

!!! note "Version 2.3 ist eine Beta"
    Sie ist vollständig, und eine kleine Gruppe erprobt sie an echten Ordnern. Behalten Sie eine Kopie
    wichtiger Dokumente, und [sagen Sie uns](https://github.com/reboulip/telcontar/issues/new/choose), was nicht
    klappt.

---

## Die Grundideen

| Idee | Was das ist |
|---|---|
| **Basis** | Ein Ordner, den telcontar verwaltet. Ihr Gedächtnis ist der Ordner `.tct/` darin, und er reist mit. |
| **Wissensstufe** | Was telcontar über ein Dokument weiß, von `L0` (erfasst) bis `L4` (von Ihnen bestätigt). |
| **Plan** | Eine Liste von Dateioperationen (verschieben, umbenennen, in den Papierkorb …). Jede Änderung geht durch einen Plan. Sie sehen ihn vorher und können ihn nachher zurücknehmen. |
| **Papierkorb** | `.tct/bin/` in der Basis. Eine entfernte Datei kommt dorthin. Nur Sie können ihn leeren (`tct purge`, oder die App für alte Dateien): Das ist das einzige Löschen von Dokumenten in telcontar. |
| **Regeln** (*policy*) | Was Sie für einen Ablageplan erlauben. Ein Plan, der sie einhält, läuft ohne neue Frage. |
| **Profil** | Eine Markdown-Datei, die telcontar an eine Art von Dokumenten anpasst: Typen, Felder, Rollen. |

## Drei Wege

- **MCP-Server** (`tct mcp`): für KI-Assistenten. `tct install <assistent>` verbindet einen.
- **Befehlszeile** (`tct`): Zustand, Scans, Pläne, Rücknahme, Einrichtung.
- **Lokale App** (`tct app`): unter Windows ein eigenes Fenster (Microsoft Edge), sonst eine Seite in Ihrem
  Browser; nur auf `127.0.0.1`.

Alle drei sprechen mit demselben lokalen Dienst. Er startet bei Bedarf und endet, wenn ihn niemand braucht.

---

## Wo anfangen

<div class="grid cards" markdown>

- **[Erste Schritte](getting-started/installation.md)**

    Telcontar installieren, den Einrichtungsassistenten starten, die erste Basis anlegen.

- **[Benutzerhandbuch](user-guide/how-it-works.md)**

    Wie eine Basis funktioniert, was Sie damit tun können, wie Sie einen Assistenten verbinden, wann ein
    Plan auf Sie wartet.

- **[Referenz der MCP-Werkzeuge](reference/mcp-tools.md)**

    Jedes Werkzeug, jede Ressource, jeder Prompt und jeder Skill des MCP-Servers.

- **[Entwicklerhandbuch](developer/contributing.md)** (englisch)

    Einen Klon einrichten, die Prüfungen starten, die Ansichten und die Windows-Pakete bauen.

</div>

---

## Die Grundsätze

- **Nie löschen.** Eine entfernte Datei kommt in den Papierkorb.
- **Nie überschreiben.** Ein vergebener Name bekommt eine Nummer, oder die Operation entfällt.
- **Sie entscheiden.** Kein KI-Werkzeug stimmt allein einem Plan zu, nimmt zurück, stellt wieder her oder leert den Papierkorb.
- **Lokal zuerst.** Index, Graph und Zwischenspeicher bleiben auf Ihrem Computer. Ein Assistent erhält den
  Text der Dokumente nur über `doc_text` und eine Seite als Bild nur über `doc_image`. Beide wenden Ihre
  Einstellungen an und protokollieren jedes Lesen.
