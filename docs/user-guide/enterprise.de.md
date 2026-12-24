# Einsatz im Unternehmen

Diese Seite ist für Administratoren. Sie behandelt die **Computerregeln** (die ein Benutzer nicht lockern kann), eine stille Einrichtung und die Prüfungen eines Downloads.

Die Computerregeln sind nicht die [Regeln](approval-policy.md#the-policy) einer Basis: Die gehören dem Benutzer, je Ablageplan.

## Die Computerregeln

Sie geben jedem Benutzer eines Computers Einstellungen vor. Telcontar wendet sie überall an, wo es die `config.toml` des Benutzers liest: Zustimmungsmodus, Senden von Text und Wahl der
Modelle sehen also alle die wirksamen Werte. Ein laufender Dienst folgt einer Änderung ohne Neustart.

Rangfolge: **Computerregeln > Einstellungen des Benutzers > Einstellungen der Basis**. Ein Benutzer oder eine Basis kann immer strenger sein.

### Wo sie liegen

| System | Datei |
|---|---|
| Windows | `<ProgramData>\telcontar\policy.toml` (meist `C:\ProgramData\telcontar\policy.toml`) |
| Linux | `/etc/telcontar/policy.toml` |
| macOS | `/Library/Application Support/telcontar/policy.toml` |

Unter Windows liest telcontar auch die Werte des Registrierungsschlüssels `HKLM\Software\Policies\telcontar`, für die Verteilung per Gruppenrichtlinie oder Intune. Je Einstellung gewinnt die
Registrierung vor der Datei.

Keine Umgebungsvariable verschiebt diese Quellen, auch `TCT_HOME` nicht.

### Wer sie schreiben darf

- **Windows:** Die Datei zählt nur, wenn sie und ihr Ordner SYSTEM oder BUILTIN\Administrators gehören. Eine Datei aus einer normalen Eingabeaufforderung gehört dem Benutzer und wird
  übergangen: Legen Sie Ordner und Datei in einer Eingabeaufforderung mit erhöhten Rechten an. Der Schlüssel unter HKLM gilt, wie er ist.
- **Linux und macOS:** Die Datei zählt nur, wenn sie und ihr Ordner root gehören und weder Gruppe noch andere sie schreiben können.

Eine übergangene Datei steht im Protokoll und hält telcontar nie an. Ein Benutzer kann also weder Regeln vorgeben noch Ihre stören.

### Aufbau

Die Datei nimmt die Schlüssel von `config.toml`, dazu `schema = 1` und eine Tabelle `[allow]`:

```toml
schema = 1

[approval]
mode = "destructive_only"

[egress]
mode = "local_only"
local_runtimes = ["mcp:corp-agent"]

[sensitivity]
default = "mask"
labels = { "Highly Confidential" = "block" }

[models]
mirror = "https://artifacts.example.com/hf"

[allow]
provider_hosts = ["api.mistral.ai"]
models = ["mistral-5-nano"]
profiles = ["generic", "is_it_project"]
local_inference = true
updates = false               # Ihre Organisation verteilt die neuen Versionen
```

In der Registrierung heißt jeder Wert wie der Schlüssel mit Punkten, Groß- und Kleinschreibung egal: `approval.mode`, `egress.mode`, `allow.provider_hosts`,
`sensitivity.labels.<bezeichnung>`. Typen:

| Typ in der Registrierung | Gelesen als |
|---|---|
| `REG_SZ`, `REG_EXPAND_SZ` (nicht aufgelöst) | Text |
| `REG_DWORD` 0 oder 1 | Wahrheitswert |
| `REG_MULTI_SZ` | Liste |

Jeder andere Typ wird abgewiesen (siehe unten). Der Schlüssel hat keine Unterschlüssel.

### Was eine Einstellung bewirkt

| Art | Einstellungen | Wirkung |
|---|---|---|
| **Mindestmaß** | `approval.mode` (`never` < `policy` < `destructive_only` < `always`), `egress.mode` (`allowed` < `local_only`), `sensitivity.*` (`allow` < `mask` < `block`) | Der strengere Wert von Computer und Benutzer gewinnt. |
| **Fester Wert** | `egress.local_runtimes`, `routing.<aufgabe>`, `models.mirror` | Der Wert des Computers ersetzt den des Benutzers. |
| **Erlaubte Liste** | `allow.provider_hosts` (ein Host, oder `*.domain`), `allow.models` (genaue Modellnamen für den eingebauten Assistenten), `allow.profiles` (Ids mitgelieferter Profile), `allow.local_inference` (Vorgabe `true`) | Alles außerhalb der Liste wird abgewiesen. Eine Basis mit einem Profil außerhalb von `allow.profiles` öffnet sich nicht. |

Hinweise:

- Jeder Schlüssel `sensitivity` des Computers außer `enabled = false` schaltet die Prüfung sensibler Daten ein.
- Jede Klasse von Daten und jede Bezeichnung hat als Mindestmaß den Wert des Computers, sonst sein `default`. Bei Bezeichnungen zählt Groß- und Kleinschreibung nicht.
- `allow.updates = false`: Telcontar sucht nie nach einer neuen Version, weder in der App noch mit `tct update`.
- `allow.local_inference = false` schickt jede Aufgabe an den Assistenten (es schlägt einen festen Wert) und verweigert jeden Modell-Download.

### Was der Benutzer sieht

- Die **Einstellungen** der App zeigen jeden vorgegebenen Wert als **gesperrt** und nennen die geltenden Quellen.
- Eine verbotene Änderung wird abgewiesen, bevor etwas geschrieben ist, mit dem Fehler `policy_locked` (Rückgabewert 3 in der Befehlszeile). Die Meldung nennt die Einstellung und ihre
  Quelle. Das betrifft:
    - Einstellungen;
    - Dienste und Modelle außerhalb der Listen: beim Setzen, bei der Einrichtung und bei der Nutzung;
    - ein Profil außerhalb der Liste: beim Anlegen einer Basis, oder wenn das eigene Profil einer Basis eines erweitert;
    - Modell-Downloads, wenn lokale Modelle aus sind.
- Ein Mindestmaß zeigt sich als die üblichen Absagen: ein Plan, der auf Zustimmung wartet (`approval_required`), Text, den ein Assistent nicht bekommt (`egress_blocked`).

### Bei einem Fehler steht alles

Eine gültige, aber unbrauchbare Quelle hält jeden Befehl an, der die Konfiguration liest, mit `config_invalid`. Die Meldung nennt die Quelle und verweist auf den Administrator. Die Gründe:

- eine Datei, die sich nicht lesen lässt oder kein gültiges TOML ist;
- ein unbekannter Schlüssel, ein Wert vom falschen Typ, oder ein neueres `schema`;
- ein Wert der Registrierung von anderem Typ.

### Bekannte Grenzen

- Unter Windows wird nur der Besitzer von Datei und Ordner geprüft, nicht die Zugriffsliste.
- `allow.local_inference = false` zusammen mit einer Regel `mask` oder `block` für `person` verweigert nicht lokalen Assistenten jedes Dokument (`pii_unchecked`): Kein lokales Modell findet
  die Namen.
- `tct uninstall --all` rührt die Computerregeln nie an, auch nichts unter HKLM oder ProgramData.

!!! note "Stand der Prüfung"
    Die Quelle Registrierung und die Prüfung des Besitzers werden auf den Windows-Rechnern von GitHub getestet, mit den Werten unter einem Testschlüssel. Von Hand geprüft im Dezember 2026: Eine
    Datei ohne Administratorrechte wird übergangen (zwei PCs mit Windows 11); mit diesen Rechten, oder über den Registrierungsschlüssel, sperrt sie die Einstellung (ein PC).

## Stille Einrichtung

`tct setup --answers setup.toml` startet den [Einrichtungsassistenten](../getting-started/quickstart.md) ohne Fragen: Die Datei gilt als Zustimmung des Benutzers, und die genannten Änderungen
geschehen.

```toml
language = "de"
runtimes = ["claude-code", "vscode"]
explorer = true                  # das Rechtsklick-Menü der Ordner (nur Windows)
models = ["gliner25-multi-int4"]
base = "D:\\Projekte\\SIRH"
profile = "is_it_project"
check = true

[provider]
id = "corp"
base_url = "https://api.mistral.ai/v1"
model = "mistral-5-nano"
# api_version = "2024-10-21"     # nur Azure OpenAI
key_env = "TCT_PROVIDER_KEY"     # die Umgebungsvariable mit dem Schlüssel
```

- Die Datei enthält nie einen Schlüssel: Ein Feld `key` wird abgewiesen, ebenso eine nicht gesetzte Variable `key_env`. Der Schlüssel kommt in den Schlüsselbund des Benutzers.
- Unbekannte Felder werden abgewiesen. Jedes Feld ist freiwillig.
- `explorer = true` wird außerhalb von Windows abgewiesen (`not_supported`), vor jeder Änderung. `tct uninstall explorer`
  entfernt das Menü.
- **Von telcontar 1.x.** Ohne `[provider]` in der Datei und in telcontar 2 übernimmt die Einrichtung Adresse, Modell und Schlüssel von 1.x, wenn die Computerregeln sie erlauben. Eine `base`, die
  1.x geordnet hat, wird migriert. Die Liste der Änderungen nennt beides. Die Einstellungen von 1.x bleiben, wie sie sind.
- Dieselbe Datei ändert beim zweiten Lauf nichts.
- `tct setup --answers setup.toml --dry-run` nennt die Änderungen und macht keine.
- `tct uninstall setup` nimmt zurück, was der Assistent vermerkt hat (Konfiguration, Schlüsselbund, geladene Modelle). Eine angelegte Basis bleibt.

## Pakete

- Das Windows-MSI gilt **je Benutzer** und braucht keine Administratorrechte. Ein Paket je Computer gibt es in 2.0 nicht. Wo die Richtlinie des Windows Installers MSI-Pakete nur Administratoren
  erlaubt (Fehler 1625), verteilen Sie das MSI mit Ihren Werkzeugen, oder geben Sie das Zip frei.
- Der **überwachte Ordnerzugriff** von Defender hindert telcontar daran, in Dokumente, Desktop und Bilder zu
  schreiben, wenn Ihre Organisation ihn einschaltet: Er kennt das Programm nicht. Ein Benutzer ohne
  Administratorrechte kann es nicht zulassen. Fügen Sie für ihn `%LOCALAPPDATA%\Programs\Telcontar\tct.exe` zu
  den zugelassenen Apps hinzu (Intune, Gruppenrichtlinie oder
  `Add-MpPreference -ControlledFolderAccessAllowedApplications`).
- Die Dateien sind nicht signiert. Eine Richtlinie gegen nicht signierte Programme sperrt sie.
- Jede Datei hat eine `.sha256`, eine Herkunftsbescheinigung und eine SBOM ([Einen Download prüfen](../getting-started/installation.md#verify-a-download)).
- Die CI prüft die festgelegten Abhängigkeiten bei jeder Änderung mit `pip-audit`. Angenommene Meldungen stehen mit Grund und Prüfdatum in `.github/pip-audit-exceptions.txt`.
