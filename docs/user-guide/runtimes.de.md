# Assistenten

Ein **KI-Assistent** (*runtime*) ist das Programm, in dem Sie mit einem Modell sprechen: Claude Code, Claude Desktop, VS Code mit Copilot, opencode und
andere. Telcontar hängt sich als MCP-Server ein (`tct mcp`), mit **Skills**, die dem Modell jeden Ablauf beibringen. Der Assistent bringt das Modell;
telcontar bringt das Gedächtnis, die Werkzeuge und die Schutzregeln.

## Unterstützte Assistenten

| Assistent | Id | Unterstützung |
|---|---|---|
| Claude Code | `claude-code` | offiziell |
| Claude Desktop (und Cowork) | `claude-desktop` | offiziell |
| VS Code mit Copilot | `vscode` | offiziell |
| opencode | `opencode` | offiziell |
| Hermes Agent | `hermes` | Gemeinschaft |
| Mistral Vibe | `vibe` | Gemeinschaft |

Mistral Vibe Work erreicht keinen lokalen MCP-Server: Es nimmt nur entfernte Server.

Ohne Assistenten nutzen Sie den **eingebauten Assistenten** der App ([So funktioniert es](how-it-works.md#the-built-in-runtime)).

## Einen Assistenten verbinden

`tct setup` bietet jeden gefundenen an. Sie können es auch selbst tun:

```bash
tct install --list                 # jeder Assistent: hier gefunden? verbunden?
tct install claude-code --dry-run  # zeigt die Änderungen, schreibt nichts
tct install claude-code opencode   # verbindet einen oder mehrere
```

`tct install` wirkt nur für Ihr Konto, ohne Administratorrechte. Es schreibt:

- den Servereintrag `telcontar` (Befehl `tct`, Argument `mcp`) in die Konfigurationsdatei des Assistenten;
- die Skills, wo es einen Ordner dafür gibt: Claude Code (`~/.claude/skills`), opencode (`~/.config/opencode/skills`) und Hermes
  (`~/.hermes/skills`).

| Assistent | Konfigurationsdatei |
|---|---|
| Claude Code | `~/.claude.json` |
| Claude Desktop | `claude_desktop_config.json` im Ordner `Claude` Ihrer Anwendungsdaten (`%APPDATA%` unter Windows, `~/Library/Application Support` unter macOS; manche Windows-Installationen nutzen [einen anderen Ordner](#claude-desktop-config-windows)) |
| VS Code | `Code/User/mcp.json` in Ihren Anwendungsdaten |
| opencode | `~/.config/opencode/opencode.json` |
| Hermes Agent | `~/.hermes/config.yaml` |
| Mistral Vibe | `~/.vibe/config.toml` |

Bevor `tct install` eine Datei ändert, legt es eine datierte Kopie in den Datenordner (`install/backups/`). Alle anderen Schlüssel der Datei bleiben. Ein
zweiter Lauf ändert nichts.

Der Eintrag enthält den **vollen Pfad** des `tct`, das installiert hat, weil ein Assistent außerhalb eines Terminals `tct` vielleicht nicht findet.
`--command <programm>` schreibt einen anderen.

**Löschen verbieten.** Ein Assistent mit Terminal kann weiter Dateien löschen: Telcontar schützt nur, was durch telcontar geht. Für Claude Code und opencode
zeigt `tct install` Regeln, die Löschbefehle verbieten (`rm`, `rmdir`, `del`, `Remove-Item` …), und wohin sie gehören. Es schreibt sie nie für Sie.

### Bekannte Grenzen

- Schließen Sie Claude Code vor der Installation: Solange es läuft, schreibt es `~/.claude.json` neu.
- Eine JSON-Datei mit Kommentaren bleibt unberührt: `tct install` zeigt den Eintrag zum Einfügen. Ebenso bei einer Hermes-Datei, die schon `mcp_servers:` hat.
- Einen Skill, der da ist und vom eigenen abweicht, ändert telcontar nicht: Es meldet ihn.
- Die Formate stammen aus der Dokumentation der Anbieter. Das von opencode ist unter Windows bestätigt; eine erste echte Installation bestätigt die anderen.

### Claude Desktop unter Windows: wo die Konfiguration liegt {#claude-desktop-config-windows}

Manche Windows-Installationen von Claude Desktop, darunter die Version aus dem Microsoft Store, lesen
nicht `%APPDATA%\Claude`. `tct install` findet den Ordner selbst: Es nimmt den ersten, den es gibt.

1. `%LOCALAPPDATA%\Claude-Data\claude_<id>\`
2. `%LOCALAPPDATA%\Packages\Claude_<id>\LocalCache\Roaming\Claude\`
3. sonst `%APPDATA%\Claude\`

### Die Werkzeuge von telcontar einmal erlauben {#approve-tools}

Claude Desktop fragt, bevor es ein Werkzeug zum ersten Mal nutzt. In den Einstellungen der
Erweiterung oder des Konnektors können Sie jedes Werkzeug immer erlauben. Wir empfehlen das für die
Werkzeuge, die nur lesen (telcontar kennzeichnet sie als nur lesend). Bei den anderen entscheiden
Sie: Diese Einstellung ändert die [Zustimmung zu Plänen](approval-policy.md) von telcontar nicht,
und ein Plan, der Ihre Zustimmung braucht, wartet weiter darauf. In Claude Code nennt eine
Berechtigungsregel in dessen Einstellungen ein Werkzeug `mcp__telcontar__<tool>`.

## Einen Assistenten trennen

```bash
tct uninstall claude-code
```

Das entfernt genau, was `tct install` geschrieben hat. Ist die Datei seither unverändert, kommt die Sicherung Byte für Byte zurück. Haben Sie sie geändert,
geht nur der Eintrag `telcontar`. Ein Skill geht nur, wenn er noch der von telcontar ist. `tct uninstall --all` trennt alle Assistenten
([Deinstallieren](../getting-started/installation.md#uninstall)).

## Andere Wege

- **Erweiterung für Claude Desktop.** Die Windows-Version hat eine `.mcpb`-Erweiterung mit einer eigenen Kopie von telcontar. Das Format ist offen, aber wir
  testen sie nur in Claude Desktop ([Installation](../getting-started/installation.md#claude-desktop-extension-mcpb)). Nehmen Sie sie oder
  `tct install claude-desktop`, nicht beide.
- **Plugin für Claude Code.** Das Repository ist auch ein Marktplatz für Claude-Code-Plugins: Das Plugin `telcontar` enthält den Servereintrag und die Skills.
  Es braucht `tct` in Ihrem PATH. In einem echten Claude Code ist es noch nicht geprüft.

## Welche Basis der Server nutzt

Ein Aufruf kann eine Basis nennen (`kb`: eine Id oder ein absoluter Pfad). Sonst nimmt der Server der Reihe nach: die Option `--kb` von `tct mcp`, die Basis mit
dem aktuellen Ordner des Assistenten, oder die einzige offene Basis. Der Server spricht die Sprache der Basis, sonst Ihre.

## Rechtsklick-Menü von Windows

```bash
tct install explorer
```

Das fügt ein Untermenü **Telcontar** hinzu, beim Rechtsklick auf einen Ordner oder auf die leere Fläche eines Ordners. Unter Windows 11 steht es unter **Weitere
Optionen anzeigen**. Der Befehl schreibt Schlüssel in die Registrierung Ihres Kontos (`HKCU\Software\Classes\Directory\shell` und
`Directory\Background\shell`), ohne Administratorrechte.

| Eintrag | Wirkung |
|---|---|
| **Übersicht öffnen** | öffnet die App bei der Übersicht der Basis, die den Ordner enthält (sonst bei der Liste der Basen) |
| **Diesen Ordner erkunden** | macht den Ordner zur Basis, wenn keine ihn enthält, scannt ihn und öffnet die Gespräche bei der Erkundung |
| **Neue Dateien ablegen** | scannt die Basis und legt die Dokumente des Ordners nur mit den lokalen Stufen ab; es braucht eine Basis mit Ablageplan (ohne ihn öffnet sich die App bei diesem Ablauf) |
| **In meinem Agenten öffnen** | startet im Ordner den ersten verbundenen Assistenten aus Ihrem PATH (Claude Code, opencode, VS Code, Hermes, Vibe) |

Kein Eintrag ruft von sich aus ein Modell auf. Ein Konsolenfenster zeigt das Ergebnis und wartet nach **Erkunden** und **Ablegen** auf die Eingabetaste.

Die Texte folgen Ihrer Sprache bei der Installation (der von Windows, wenn Sie keine gewählt haben); starten Sie `tct install explorer` nach einem Wechsel erneut.
`tct uninstall explorer` entfernt das Untermenü, außer Sie haben seine Schlüssel geändert.

!!! tip
    Unter Windows 11 öffnet **Umschalt** + Rechtsklick sofort das volle Menü.
