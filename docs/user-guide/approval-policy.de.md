# Zustimmung und Regeln

Jede Änderung an Ihrem Ordner ist ein [Plan](how-it-works.md#plans). Diese Seite sagt, wann ein Plan auf Sie wartet, wie Sie zustimmen, und wie **Regeln** die
Ablagen allein laufen lassen, die Sie erlauben. Was läuft, steht im Journal, löscht nichts und lässt sich mit `tct undo` zurücknehmen.

## Zustimmungsmodi

| Modus | Welche Pläne auf Sie warten |
|---|---|
| `always` | alle |
| `destructive_only` | Pläne mit `move`, `rename`, `trash`, `archive` oder `quarantine`; Pläne nur aus `mkdir`, `write_file` und `set_category` laufen |
| `policy` (Vorgabe) | Pläne, die den geltenden Regeln nicht folgen; ohne geltende Regeln alle |
| `never` | keine (weiter im Journal, weiter ohne Löschen) |

Wählen Sie den Modus in der App (**Einstellungen → Ihre Zustimmung**) oder in Ihrer `config.toml`:

```toml
[approval]
mode = "policy"
```

Von streng nach locker: `always` > `destructive_only` > `policy` > `never`. Eine Basis kann in ihrer `.tct/kb.toml` einen strengeren Modus verlangen
(`approval_mode = "always"`), nie einen lockereren: Ein Ordner von Kollegen kann Ihren Schutz also nicht abschalten. Ein Administrator kann ein Mindestmaß
vorgeben ([Einsatz im Unternehmen](enterprise.md)). Keine Umgebungsvariable und kein Werkzeug ändert den Modus.

## Einem Plan zustimmen

Wenn ein Plan auf Sie wartet, stimmen Sie an einem dieser Orte zu. Jeder zeigt zuerst, was der Plan tut.

- **Ein Formular in Ihrem Assistenten.** Wenn das Modell einen Plan anwendet, zeigt der Assistent ein kurzes Formular: die Zahl der Operationen je Art, die
  Prüfungen und den genannten Grund. Keine Datei wird gelöscht, und der Plan lässt sich zurücknehmen.
- **Die Seite des Plans**: in einem Assistenten mit MCP Apps, oder unter **Pläne** in der App. Sie nennt die Änderungen, die Prüfungen und die Ordner vorher und
  nachher. Sie können **zustimmen**, **ändern** (Operationen entfernen, oder ein Dokument in einen anderen Kategorieordner schicken) oder mit einer Notiz
  **ablehnen**.
- **Das Terminal:**

  ```bash
  tct plan preview <plan_id>
  tct plan approve <plan_id>    # fragt nach Ihrer Zustimmung; Vorgabe ist nein
  tct plan apply <plan_id>
  ```

  `tct plan approve` braucht Sie am Terminal. Eine Option `--yes` gibt es nicht.

Ein Assistent ohne Formulare bekommt „approval required“ und nennt Ihnen die Id des Plans: Stimmen Sie in der App oder mit `tct plan approve` zu. Ein Plan, der sich
nach Ihrem Lesen ändert, muss neu gezeigt und genehmigt werden. Ein abgelehnter Plan läuft in keinem Modus, bis Sie ihn ändern oder ihm zustimmen.

Kein KI-Werkzeug kann allein einem Plan zustimmen. Der eingebaute Assistent, ohne Person gestartet, lehnt jede solche Anfrage ab.

## Die Regeln {#the-policy}

**Regeln** (*policy*) halten fest, was Sie für eine Version eines Ablageplans erlauben: wohin Dokumente dürfen, welche Namen sie bekommen, was in den Papierkorb
darf. Ein Plan, bei dem jede Operation den geltenden Regeln **folgt**, läuft ohne Frage und lässt sich ganz zurücknehmen. Eine einzige Operation außerhalb der
Regeln lässt den ganzen Plan warten.

### Wie Regeln in Kraft treten

**Wenn Sie einen Ablageplan bestätigen**, setzt telcontar auch Regeln für ihn in Kraft. Es sagt das, bevor Sie bestätigen.

- Gelten schon Regeln für eine ältere Version, gehen sie auf die neue über.
- Sonst gelten die **Vorgaben**: nur unlesbare Dokumente vormerken, keine Merkmale für den Papierkorb, Ablagen ab einer Sicherheit von 0,9 und eine
  Kontrollstichprobe von 10 %.
- Haben Sie die neuesten Regeln widerrufen, setzt das Bestätigen keine in Kraft: Ihr Widerruf gewinnt.

**Aus einem Vorschlag.** Ein Modell kann andere Regeln vorschlagen (`policy_propose`). Sie stimmen im Formular, auf der Seite oder mit `tct policy approve` (am
Terminal) zu.

```bash
tct policy show       # der Modus und die geltenden Regeln (sonst die neuesten)
tct policy revoke     # keine Regeln mehr in Kraft: Jeder Plan wartet wieder auf Sie
```

Regeln sind Dateien mit Versionen in `.tct/policy/`. Sie gelten **nur auf diesem Computer**: Ihre Zustimmung steht in Ihrem Datenordner, mit einer Prüfsumme der
Regeln und ihres Ablageplans. Eine geänderte Datei, oder Regeln von einem anderen Computer, gelten hier erst nach Ihrer Zustimmung.

### Was den Regeln folgt

| Operation | Folgt den Regeln, wenn |
|---|---|
| `move`, `set_category` | die Ablage des Dokuments diese Kategorie nennt und sicher genug ist (siehe unten) |
| `mkdir` | sie einen Kategorieordner des Ablageplans anlegt, oder einen darüber |
| `rename` | der neue Name der ist, den das Namensmuster aus sicheren Feldern ergibt |
| `trash` | der Grund ein Merkmal der Regeln ist, das telcontar prüfen kann: eine gleiche Kopie, die nicht die behaltene ist, eine leere Datei, eine temporäre Office-Datei, eine Systemdatei (`Thumbs.db`, `desktop.ini` …) |
| `quarantine` | der Grund ein gescheitertes Auslesen ist |
| `write_file` | sie unter `.tct/notes/` schreibt |
| `archive` | nie |

**Sicher genug.** Eine Ablage kommt aus einer Stufe: Ablageregeln, Nachbarn, lokaler Sortierer, Modell oder Sie. Sie folgt den Regeln, wenn ihre Sicherheit deren Schwelle
(Vorgabe 0,9) und die Untergrenze ihrer Stufe erreicht. Vor einer Eichung liegt die Untergrenze für Ablageregeln und Nachbarn bei 0,9, und der lokale Sortierer genügt nie.
`tct ventilate --calibrate` misst jede Stufe an den Ablagen, die Sie gewählt haben, und setzt daraus ihre Untergrenze.

**Kontrollstichprobe.** Zu jedem Plan, der nach den Regeln läuft, nennt telcontar einige Operationen, die Sie danach prüfen sollten (Vorgabe 10 %, mindestens 3).
`tct plan preview` und der Vermerk der Zustimmung zeigen sie. Die Stichprobe hält nichts auf.

## Pläne, die Ihre eigenen Entscheidungen ausführen {#plans-that-carry-out-your-own-decisions}

In jedem Modus außer `always` braucht ein Plan keine weitere Zustimmung, wenn er nur ausführt, was Sie schon entschieden haben:

- die Mitglieder `duplicate` einer von Ihnen bestätigten Gruppe in den Papierkorb legen, oder ein Dokument, das Sie für wertlos halten;
- die Mitglieder `superseded` einer von Ihnen bestätigten Gruppe archivieren (nach `_archive/<sein Ordner>`), oder ein Dokument, das Sie als Kontext einstufen.

Telcontar vergleicht jede Operation beim Ausführen noch einmal mit Ihren Entscheidungen. Hat sich der Inhalt eines Dokuments seither geändert, wartet der Plan auf Sie. Was
ein Modell im Gespräch sagt, zählt nie als solche Entscheidung.

## Läufe ohne Person

`tct ventilate` und der Eintrag **Neue Dateien ablegen** stimmen nie einem Plan zu. Mit Regeln laufen die sicheren Ablagen allein, und der Rest wartet in der Prüfung auf
Sie. Siehe [Ablage](journeys.md#ventilation).
