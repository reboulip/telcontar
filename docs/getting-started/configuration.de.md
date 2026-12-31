# Konfiguration

Die meisten bearbeiten nie eine Datei: `tct setup` und die **Einstellungen** der App (`tct app`) reichen. Diese Seite sagt, wo die
Einstellungen liegen und was jede tut.

Es gibt drei Ebenen. Bei der Sicherheit gewinnt immer die strengere:

1. die **Computerregeln** eines Administrators ([Einsatz im Unternehmen](../user-guide/enterprise.md));
2. Ihre **Einstellungen**, `config.toml` im Datenordner;
3. die **Einstellungen der Basis**, `.tct/kb.toml` in jeder Basis. Sie reisen mit dem Ordner und können deshalb nur strenger machen.

## Der Datenordner {#the-data-folder}

Telcontar hält seine eigenen Dateien in einem Datenordner, außerhalb Ihrer Dokumente:

| System | Ordner |
|---|---|
| Windows | `%LOCALAPPDATA%\telcontar` |
| Linux | `~/.local/share/telcontar` |
| macOS | `~/Library/Application Support/telcontar` |

| Darin | Was |
|---|---|
| `config.toml` | Ihre Einstellungen |
| `kbs/<id der basis>/` | je Basis: der lokale Index, der Wissensgraph, der Textspeicher, das Protokoll gesendeter Texte, der Nachweis Ihrer Zustimmung zu Regeln und die Eichung. `tct rebuild --all` baut Index und Graph aus der Basis neu |
| `models/` | die Gewichte der lokalen Modelle (`tct models pull`) |
| `daemon/` | Sperre, Prozessnummer und Protokolle des lokalen Dienstes (telcontar schreibt keine Namen, Ordner oder Inhalte von Dokumenten hinein) |
| `updates/` | die zuletzt geladene Aktualisierung und ihr Protokoll |
| `install/` | die Liste des Installierten und die Sicherungen der von `tct install` geänderten Dateien |

**`TCT_HOME`.** Diese Umgebungsvariable wählt einen anderen Datenordner. Jeder Datenordner hat seinen eigenen Dienst: Zwei Werte
ergeben zwei getrennte Einrichtungen. Die Computerregeln verschiebt sie nicht.

## `config.toml`

- Ohne Datei gelten die Vorgaben. Lesen legt die Datei nie an.
- Der laufende Dienst liest die Datei neu, wenn sie sich ändert, außer den Schlüsseln unter `[daemon]`: Die liest er beim Start.
- Eine Datei, die kein gültiges TOML ist, hält jeden Befehl mit `config_invalid` an.
- Der Modellschlüssel steht nie in dieser Datei: Er liegt im Schlüsselbund des Systems.

```toml
language = "de"                  # en, fr oder de: die App, die Prompts und die Ausgaben

[approval]
mode = "policy"                  # always | destructive_only | policy | never

[egress]
mode = "allowed"                 # allowed | local_only
local_runtimes = []              # MCP-Clients, die Sie für lokal erklären, z. B. ["mcp:my-local-agent"]

[sensitivity]
enabled = false                  # als Vorgabe aus
default = "allow"                # allow | mask | block
labels = {}                      # Microsoft-Purview-Bezeichnung → Aktion
pii = {}                         # email, phone, iban, person → Aktion

[routing]                        # wo jede Aufgabe läuft: local (dieser Prozessor) oder runtime (ein Modell)
entities = "local"
pii = "local"
ocr = "local"                    # der Text gescannter Seiten; runtime: Scans werden nicht gelesen
pair_presort = "local"
prequalify = "runtime"
classify = "runtime"
summarise = "runtime"
extract_ku = "runtime"

[models]
# mirror = "https://mirror.example.com/hf"   # ein interner Spiegel für Modelle (sonst: Hugging Face)

[updates]
check = true                     # bei jedem Öffnen der App nach einer neuen Version suchen

[graph]
engine = "relate"                # relate (Vorgabe) | ladybug (braucht den Zusatz ladybug)

[runtime]
provider = "default"             # der Dienst des eingebauten Assistenten
parallel = 4                     # gleichzeitig gelesene Dokumente eines Laufs ohne Dialog, 1 bis 8; 1 für
                                 # ein lokales Modell oder ein strenges Ratenlimit (nur in der Datei)

[providers.default]
base_url = "https://api.mistral.ai/v1"
model = "mistral-5-nano"
api = "chat_completions"         # chat_completions | responses
# api_version = "2024-10-21"     # nur Azure OpenAI
price_input_per_m = 0.105        # Ihr Preis je Million Token, für Schätzungen:
price_output_per_m = 0.30        # prüfen Sie ihn auf der Seite Ihres Anbieters

[daemon]
idle_timeout = 900               # Sekunden ohne Client und Aufgabe, bis der Dienst endet
watch = true                     # eine Basis neu scannen, wenn sich ihre Dateien ändern
watch_debounce = 2.0             # längste Dauer einer Reihe von Änderungen, in Sekunden; eine halbe Sekunde Ruhe schließt sie ab
```

Den Zustimmungsmodus ändern Sie in den Einstellungen der App oder in dieser Datei. Keine Umgebungsvariable, kein Werkzeug und kein
KI-Modell ändert ihn. Siehe [Zustimmung und Regeln](../user-guide/approval-policy.md).

## Einstellungen in der App

Die **Einstellungen** von `tct app` ändern:

- die Sprache der App und die feste Sprache einer Basis;
- den Zustimmungsmodus;
- wo jede Aufgabe läuft, das Senden von Text nach außen und die Liste der lokalen Assistenten;
- die Modelldienste: einen hinzufügen, bearbeiten oder entfernen, seinen Schlüssel ablegen, den genutzten wählen, prüfen, ob er antwortet;
- das Profil der Basis (ein Formular, siehe [Profile](../user-guide/profiles.md)).

Was die Computerregeln vorgeben, ist als gesperrt gezeigt. Von hier starten Sie auch den Einrichtungsassistenten neu.

**Fehler.** **Einstellungen**, **Fehler** (**Fehler ansehen**) zeigt die Fehler des Protokolls. **Kopieren**, dann
**Formular öffnen**: Das Formular auf GitHub ist öffentlich, lesen Sie den Text also, bevor Sie ihn einfügen. Die App sendet nichts.
Die Seite nennt den Pfad des vollständigen Protokolls, wie auch `tct daemon --status`.

## Modelldienste und Schlüssel

Der eingebaute Assistent (die Gespräche der App, `tct analyze --run`, `tct ventilate --llm`) braucht einen OpenAI-kompatiblen Dienst. Mit
Claude Code, VS Code oder einem anderen Assistenten brauchen Sie keinen: Die haben ihr eigenes Modell.

- Ein Dienst ist eine Tabelle `[providers.<id>]`. Seine `base_url` muss `https` nutzen, oder `http` nur zu diesem Computer
  (`localhost`, `127.0.0.1`, `::1`): So geht ein Schlüssel nie im Klartext durch ein Netz.
- Azure OpenAI: Geben Sie `api_version` an.
- Der Schlüssel liegt im Schlüsselbund des Systems (Windows-Anmeldeinformationsverwaltung, macOS-Schlüsselbund, Secret Service unter
  Linux): ein Eintrag je Dienst, `telcontar.provider.<id>`, Benutzer `api_key`. Geben Sie ihn mit `tct setup` oder der App ein. Ohne
  nutzbaren Schlüsselbund weigert sich telcontar, einen Schlüssel abzulegen oder zu lesen: Es gibt keinen Rückfall in Klartext.
- Nur Sie setzen Dienst und Schlüssel. Kein MCP-Werkzeug kann sie ändern: Ein Modell wählt nie, wohin seine eigenen Aufrufe gehen.
- Zum Ändern oder Entfernen eines Dienstes öffnen Sie **Einstellungen**, **Ihr Modell**, dann **Bearbeiten** daneben.
  **Diesen Dienst und seinen Schlüssel entfernen** löscht beides sofort. War er der genutzte, wird keiner genutzt, bis Sie einen wählen.
  Ohne erreichbaren Schlüsselbund wird nichts entfernt.
- Preise sind Ihre Angaben, nur für Schätzungen. Ohne Preis nennt die Schätzung nur Token.

## Gesendeter Text und sensible Daten {#egress-and-sensitivity}

**Senden** (*egress*) heißt: Inhalt eines Dokuments verlässt telcontar zu einem Modell. Ein Assistent bekommt Text über `doc_text` und eine Seite als Bild über `doc_image`.
Telcontar prüft jedes Lesen und protokolliert es (beim Text je Passage) im lokalen Index der Basis. Lokale Befehle (`tct`, die App) und lokale
Modelle zählen nicht als Senden.

- `[egress] mode = "local_only"` verweigert Text jedem Assistenten, außer denen in `local_runtimes`. Ein Client heißt `mcp:` und dann so,
  wie er sich selbst nennt (zum Beispiel `mcp:claude-code`); `tct log` zeigt den Namen in der Spalte **by**. Mit dem Eintrag erklären
  Sie, dass er lokal läuft; telcontar kann das nicht beweisen.
- Eine Basis kann in ihrer `.tct/kb.toml` strenger sein: `[egress] mode = "local_only"`, oder
  `allowlist_dirs = ["Public", "Specs/Released"]`, um nur Text aus diesen Ordnern zu geben.
- Der eingebaute Assistent sendet, was er liest, an Ihren Dienst. Im lokalen Modus wird auch er abgewiesen, außer Sie erklären ihn für
  lokal.

**Sensible Daten** werden als Vorgabe nicht geprüft. Mit `enabled = true` wird jedes Lesen geprüft:

- **Bezeichnungen**: die Microsoft-Purview-Vertraulichkeitsbezeichnung einer Office-Datei. `block` verweigert das Dokument, `mask`
  verdeckt darin alle personenbezogenen Daten.
- **Personenbezogene Daten**: E-Mail-Adressen, Telefonnummern und IBAN (nach Muster gefunden) und Namen von Personen (vom lokalen Modell
  gefunden). `mask` ersetzt sie (`[EMAIL]`, `[PHONE]`, `[IBAN]`, `[PERSON]`); `block` verweigert das Dokument.
- Eine Regel `person`, die verdeckt oder sperrt, verlangt, dass das lokale Modell das Dokument gelesen hat (`tct analyze`, mit
  `entities` auf `local`). Sonst wird das Lesen verweigert (`pii_unchecked`): Im Zweifel sagt telcontar nein.
- Ein Seitenbild lässt sich nicht verdecken. Wenn eine Regel verdeckt oder sperrt, liest telcontar die Seite zuerst mit der
  [lokalen Texterkennung](../user-guide/local-inference.md#scanned-pages) und verweigert das Bild, wenn es solche Daten findet oder nicht prüfen kann.
  Geprüft wird nur Text, keine Gesichter, Unterschriften oder Handschrift.
- Bezeichnungen in PDF-Dateien werden noch nicht gelesen.

## Wo jede Aufgabe läuft

Jede Aufgabe läuft auf dem Prozessor dieses Computers (`local`, mit den [lokalen Modellen](../user-guide/local-inference.md)) oder über ein
Modell (`runtime`). Sie legen das einmal fest, für alle Basen. Fehlt das Modell einer Aufgabe auf `local`, läuft sie über den Assistenten,
und der Bericht sagt es (außer bei `ocr`: Dann werden Scans nicht gelesen).

## Einstellungen einer Basis: `.tct/kb.toml`

`tct init` schreibt diese Datei. Sie können sie bearbeiten; telcontar behält Ihre Kommentare und unbekannte Schlüssel.

| Schlüssel | Bedeutung |
|---|---|
| `name` | Angezeigter Name (Vorgabe: der Name des Ordners). |
| `profile` | Die Id eines mitgelieferten Profils, oder `local` für die `.tct/profile.md` der Basis. |
| `lang` | Legt die Sprache dieser Basis fest (`en`, `fr`, `de`). |
| `approval_mode` | Ein strengerer Zustimmungsmodus für diese Basis. Er lockert Ihren nie. |
| `auto_scan` | `false`: kein neuer Scan, wenn sich Dateien ändern. |
| `[budget] cap_tokens` | Höchstzahl der Token eines Laufs des eingebauten Assistenten in dieser Basis (0: keine Grenze). |
| `[egress]` | `mode` und `allowlist_dirs`, siehe oben. |
| `[discovery]` | `sample_ratio` (Vorgabe 0.10) und `sample_cap` (Vorgabe 30): die Größe einer Erkundungsrunde. |
| `[trash] remind_days` | Nach wie vielen Tagen im Papierkorb die App anbietet, Dateien zu löschen (Vorgabe 60, mindestens 30; 0: nie). Auch in den Einstellungen der App. |

**`.tctignore`** an der Wurzel der Basis schließt Dateien und Ordner aus, in der Schreibweise von `.gitignore`. `.tct/` und der Papierkorb
sind immer ausgeschlossen.
