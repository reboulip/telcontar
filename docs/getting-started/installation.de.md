# Installation

Telcontar läuft unter Windows, Linux und macOS. Unter Windows gibt es Pakete, die kein Python brauchen. Überall können Sie
es mit [uv](https://docs.astral.sh/uv/) installieren.

| Sie wollen | Nehmen Sie |
|---|---|
| Windows, ohne Python, mit `tct` im PATH | das [MSI](#windows-msi) |
| Windows, ohne Installationsprogramm | das [Zip](#windows-zip) |
| nur Claude Desktop, unter Windows | die [MCPB-Erweiterung](#claude-desktop-extension-mcpb) |
| jedes System, oder den neuesten Code | [uv](#with-uv-any-os) |

Nach der Installation fragt ein Einrichtungsassistent, was Sie wollen. Es ist derselbe an drei Stellen: Öffnen Sie
**Telcontar** im Windows-Startmenü, starten Sie `tct app`, oder starten Sie `tct setup`, um im Terminal zu antworten. Die App
zeigt ihn beim ersten Öffnen. Siehe [Schnellstart](quickstart.md).

!!! warning "Auf einem Firmen-PC"
    Lassen Sie die Installation zuerst von Ihrer IT-Abteilung freigeben, egal welches Paket Sie nehmen. Die Dateien sind
    nicht signiert, und telcontar gibt den Text Ihrer Dokumente an ein KI-Modell. Diese Seite sagt, wie sich jedes Paket
    verhält, nicht, dass Ihre Organisation es erlaubt: Eine Installation ohne ihre Zustimmung geschieht auf eigenes Risiko.
    Für Ihre IT-Abteilung: [Einsatz im Unternehmen](../user-guide/enterprise.md).

---

## Windows-Pakete

Jede Version hat Windows-Dateien für **x64** und **ARM64**. Nehmen Sie die passende (Einstellungen → System → Info →
Systemtyp). Sie liegen auf der [Seite der Versionen](https://github.com/reboulip/telcontar/releases), und nur dann, wenn der
ganze Windows-Bau gelungen ist.

| Datei | Was das ist |
|---|---|
| `telcontar-<version>-windows-<arch>.msi` | Installation nur für Ihr Konto. Ohne Administratorrechte. |
| `telcontar-<version>-windows-<arch>.zip` | Dasselbe Programm, ohne Installation. |
| `telcontar-<version>-windows-<arch>.mcpb` | Erweiterung für Claude Desktop. |

Neben jeder Datei liegt eine `.sha256`. Siehe [Einen Download prüfen](#verify-a-download).

Die Pakete enthalten das Programm `tct.exe` und alles, was es braucht, auch den Code für lokale Modelle (die Gewichte der
Modelle laden Sie später, wenn Sie es wollen).

### Die Dateien sind nicht signiert

Windows SmartScreen kann „Der Computer wurde durch Windows geschützt“ zeigen:

1. Wählen Sie **Weitere Informationen**.
2. Wählen Sie **Trotzdem ausführen**.

Auf einem verwalteten PC kann eine Anwendungssteuerung nicht signierte Programme sperren. Das entscheidet Ihre Organisation:
Fragen Sie Ihre IT-Abteilung.

Der erste Start ist langsam: Microsoft Defender prüft das Programm. Danach startet es schnell.

### Windows blockiert eine Basis in Dokumente {#protected-folders}

Windows kann Dokumente, Desktop und Bilder vor Ransomware schützen, auch wenn sie in OneDrive liegen
(„Überwachter Ordnerzugriff“). Ein Programm, das Windows nicht kennt, kann dort nicht schreiben, also kann
telcontar dort keine Basis anlegen. Der Fehler ist `write_refused` (in 2.0.0 `internal`). Die App
zeigt dann **telcontar zulassen**: klicken Sie darauf und bestätigen Sie die Frage von Windows. In einem
Terminal: `tct allow-folders`. Von Hand:

1. Öffnen Sie **Windows-Sicherheit → Viren- & Bedrohungsschutz → Ransomware-Schutz**.
2. Wählen Sie, eine App durch den überwachten Ordnerzugriff zuzulassen, und fügen Sie
   `%LOCALAPPDATA%\Programs\Telcontar\tct.exe` hinzu (beim Zip die `tct.exe`, die Sie starten). Windows
   verlangt Administratorrechte.
3. Führen Sie `tct daemon --stop` aus und öffnen Sie telcontar neu: Windows liest die Erlaubnis beim Start
   eines Programms.

Oder legen Sie die Basis in einen Ordner, der nicht geschützt ist. Auf einem verwalteten PC fragen Sie Ihre IT.

### Windows-MSI {#windows-msi}

Öffnen Sie die `.msi`-Datei. Sie installiert nur für Ihr Konto:

- Das Programm kommt nach `%LOCALAPPDATA%\Programs\Telcontar`.
- Dieser Ordner kommt in Ihren `PATH`, also geht `tct` in einem **neuen** Terminal.
- Ein Eintrag **Telcontar** im Startmenü öffnet die lokale App (`tct app`).

Wenn Sie „Diese Installation ist durch die Systemrichtlinie nicht zugelassen“ sehen (**Fehler 1625**), dürfen auf Ihrem PC nur
Administratoren MSI-Pakete installieren. Das ist auf verwalteten PCs üblich: Bitten Sie Ihre IT-Abteilung, das MSI zu
verteilen oder das Zip freizugeben. Auf einem eigenen PC nehmen Sie das Zip.

Zum Aktualisieren siehe [Aktualisieren](#update).

### Windows-Zip {#windows-zip}

Das Zip hat kein Installationsprogramm. Lassen Sie es in einer Firma von Ihrer IT-Abteilung freigeben, wie jedes andere
Programm.

Entpacken Sie es, wo Sie wollen. Es enthält einen Ordner `telcontar-<version>-windows-<arch>` mit `tct.exe`. Starten Sie
`tct.exe` aus diesem Ordner, oder nehmen Sie den Ordner selbst in Ihren `PATH` auf.

### Erweiterung für Claude Desktop (MCPB) {#claude-desktop-extension-mcpb}

Eine `.mcpb`-Datei ist ein lokaler MCP-Server mit seiner Beschreibung. Das
[Format ist offen](https://github.com/modelcontextprotocol/mcpb), andere Programme können es also lesen. Wir testen unsere
Datei nur in Claude Desktop. Für die anderen Assistenten nehmen Sie `tct install`
([Assistenten](../user-guide/runtimes.md)).

Nehmen Sie die `.mcpb`-Datei Ihrer Architektur, dann wahlweise:

- die Datei doppelklicken (am einfachsten);
- oder sie in das Fenster von Claude Desktop ziehen;
- oder über die Menüs von Claude Desktop, hier mit ihren englischen Namen: **Settings → Extensions →
  Advanced settings → Install Extension**. In neueren Versionen: **Settings → Desktop app**, dann
  **Manage** neben **Extensions**.

Siehe danach [Die Werkzeuge von telcontar einmal erlauben](../user-guide/runtimes.md#approve-tools).
Die Erweiterung startet `tct.exe mcp` aus ihrer eigenen Kopie von telcontar. Sie nimmt
`tct` nicht in Ihren PATH auf: Für die Befehlszeile und die App installieren Sie auch das MSI oder das Zip.

Nehmen Sie die Erweiterung **oder** `tct install claude-desktop`, nicht beide, sonst hat Claude Desktop zwei telcontar-Server.

---

## Mit uv (jedes System) {#with-uv-any-os}

[Installieren Sie zuerst uv](https://docs.astral.sh/uv/getting-started/installation/). uv findet oder lädt ein Python für Sie.
Telcontar läuft mit Python 3.12 bis 3.15. Der Zusatz `local` unten geht nur bis 3.14, weil ONNX Runtime noch kein Paket für
3.15 hat.

```bash
uv tool install telcontar
```

Um auch kleine Modelle auf Ihrem Prozessor zu nutzen ([lokale Modelle](../user-guide/local-inference.md)):

```bash
uv tool install "telcontar[local]"
```

Sie können auch das Wheel einer Version installieren:

```bash
uv tool install ./telcontar-<version>-py3-none-any.whl
```

Unter Windows ARM64 baut uv eine Abhängigkeit (`relate-db`) selbst: Der Computer braucht die Rust-Werkzeuge. Das MSI und das
Zip für ARM64 brauchen sie nicht.

Prüfen Sie die Installation:

```bash
tct --version
tct install --list     # die Assistenten auf diesem Computer
```

Um an telcontar selbst zu arbeiten, siehe [Mitarbeiten](../developer/contributing.md) (englisch).

## Rechtsklick-Menü unter Windows {#explorer-menu}

Ein Menü **Telcontar** auf den Ordnern im Windows-Explorer: die Übersicht öffnen, den Ordner erkunden, neue
Dateien ablegen, ihn in Ihrem Agenten öffnen. Unter Windows 11 steht es unter **Weitere Optionen anzeigen**.
Die Einrichtung bietet es an (die App und `tct setup`), in Ihrer Sprache. Sie können es auch selbst
hinzufügen oder entfernen:

```bash
tct install explorer
tct uninstall explorer
```

---

## Einen Download prüfen {#verify-a-download}

Jede Datei hat zwei Nachweise:

- eine **`.sha256`-Datei**, `<Prüfsumme>  <Dateiname>`;
- eine **Herkunftsbescheinigung** (*attestation*): Sie beweist, dass der Veröffentlichungsablauf dieses Repositorys die Datei
  gebaut hat.

Prüfen Sie die Prüfsumme in PowerShell (die Antwort muss `True` sein):

```powershell
$f = "telcontar-<version>-windows-x64.msi"
(Get-FileHash $f -Algorithm SHA256).Hash -eq (Get-Content "$f.sha256").Split(" ")[0]
```

Unter Linux (`shasum -a 256 -c` unter macOS):

```bash
sha256sum -c telcontar-<version>-py3-none-any.whl.sha256
```

Prüfen Sie die Bescheinigung mit der [GitHub-Befehlszeile](https://cli.github.com/):

```bash
gh attestation verify <file> --repo reboulip/telcontar
```

### Liste der Bestandteile (SBOM)

Jede Version hat auch CycloneDX-SBOM-Dateien, jede mit `.sha256` und Bescheinigung:

| Datei | Inhalt |
|---|---|
| `telcontar-<version>-source.cdx.json` | die festgelegten Abhängigkeiten von Wheel und Sdist, mit jedem Zusatz |
| `telcontar-<version>-windows-<arch>.cdx.json` | die Bauumgebung dieses Windows-Pakets (auch die Bauwerkzeuge) |

---

## Aktualisieren {#update}

**In der App:** Einstellungen → **Version** → **Nach einer neuen Version suchen**. Mit dem MSI lädt ein weiterer Klick die neue
Version, prüft ihre SHA-256 und installiert sie: Telcontar endet und öffnet sich wieder in einem neuen Tab. `tct update` tut
dasselbe im Terminal.

Die App sucht bei jedem Öffnen nach einer neuen Version und zeigt oben einen Knopf, wenn es eine gibt. Ohne Ihren Klick
installiert sie nichts. Sie fragt GitHub nach der Liste der Versionen und sendet nichts über Sie. Um das abzustellen, nehmen Sie
am selben Ort das Häkchen weg.

| Installiert mit | Zum Aktualisieren |
|---|---|
| dem MSI | die App oder `tct update`, oder öffnen Sie selbst das neuere MSI |
| uv | `tct daemon --stop`, dann `uv tool upgrade telcontar` |
| dem Zip | das neuere entpacken und den alten Ordner entfernen |
| der MCPB-Erweiterung | die neuere `.mcpb` in Claude Desktop installieren |

Ihre Einstellungen, Ihre Basen und die verbundenen Assistenten bleiben. Die Skills Ihrer Assistenten folgen der neuen Version,
außer Sie haben sie geändert. Eine Aktualisierung per MSI beendet die telcontar-Server, die Ihre KI-Programme offen halten:
Schließen Sie diese Programme und öffnen Sie sie neu.

Ein älteres MSI installiert sich nicht über eine neuere Version. Um zurückzugehen, deinstallieren Sie zuerst; Ihre Daten bleiben.

---

## Deinstallieren {#uninstall}

Telcontar schreibt einiges außerhalb seines Ordners: Einträge in den Konfigurationsdateien Ihrer Assistenten, Skills, das
Rechtsklick-Menü von Windows, Schlüssel im Schlüsselbund des Systems. Entfernen Sie zuerst das, dann das Programm.

```bash
tct uninstall --all
```

1. Es beendet den lokalen Dienst.
2. Es nimmt zurück, was telcontar installiert hat: die Einträge und Skills der Assistenten, was `tct setup` vermerkt hat, das
   Rechtsklick-Menü und die Schlüssel der Dienste von telcontar. Eine Datei, die Sie seither geändert haben, behält Ihre
   Änderungen; nur der telcontar-Eintrag geht.
3. Es fragt, ob der Datenordner weg soll (Einstellungen, Indizes der Basen, geladene Modelle). Vorgabe ist nein. `--keep-data`
   oder `--remove-data` antwortet im Voraus.

Der Datenordner bleibt auch ohne Terminal, mit `--json`, oder wenn ein Schritt scheitert (starten Sie den Befehl erneut). Wenn
Sie ihn behalten, bleiben die Dienste in `config.toml` ohne ihre Schlüssel: Geben Sie nach einer neuen Installation den Schlüssel
in den Einstellungen wieder ein.

Entfernen Sie dann das Programm:

- **MSI:** Einstellungen → Apps → Telcontar → Deinstallieren. Das MSI startet dabei auch
  `tct uninstall --all --keep-data` und behält Ihren Datenordner (`%LOCALAPPDATA%\telcontar`).
- **Zip:** Löschen Sie seinen Ordner.
- **MCPB:** Entfernen Sie die Erweiterung in den Einstellungen von Claude Desktop.
- **uv:** `uv tool uninstall telcontar`.

**Nie entfernt** wird:

- Ihre Dokumente;
- der Ordner `.tct/` jeder Basis, mit Papierkorb (`.tct/bin/`) und Gedächtnis. `tct uninstall --all` nennt jeden Pfad: Löschen
  Sie ihn von Hand, wenn Sie das wollen;
- der Steckbrief `README.md`, den eine Basis an ihrer Wurzel geschrieben hat;
- Computerregeln eines Administrators ([Einsatz im Unternehmen](../user-guide/enterprise.md));
- der Ordner und der Schlüssel von telcontar 1.x.

Um nur einen Assistenten zu entfernen: `tct uninstall <assistent>` (zum Beispiel `tct uninstall opencode`). Siehe
[Assistenten](../user-guide/runtimes.md).
