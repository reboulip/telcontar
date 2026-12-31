# Zustimmung und Regeln

Jede Änderung an Ihrem Ordner ist ein [Plan](how-it-works.md#plans). Diese Seite sagt, wann ein Plan auf Sie wartet, wie Sie zustimmen, und wie **Regeln** die
Ablagen allein laufen lassen, die Sie erlauben. Was läuft, steht im Journal, löscht nichts und lässt sich mit `tct undo` zurücknehmen, oder in der App mit der Schaltfläche **Rückgängig** des angewendeten Plans.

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
| `rename` | der neue Name der ist, den das Namensmuster aus ausreichend sicheren Feldern ergibt (siehe [Eine Namensregel](#a-naming-convention)) |
| `trash` | der Grund ein Merkmal der Regeln ist, das telcontar prüfen kann: eine gleiche Kopie, die nicht die behaltene ist, eine leere Datei, eine temporäre Office-Datei, eine Systemdatei (`Thumbs.db`, `desktop.ini` …) |
| `quarantine` | der Grund ein gescheitertes Auslesen ist |
| `write_file` | sie unter `.tct/notes/` schreibt |
| `archive` | nie |

**Sicher genug.** Eine Ablage kommt aus einer Stufe: Ablageregeln, Nachbarn, lokaler Sortierer, Modell oder Sie. Sie folgt den Regeln, wenn ihre Sicherheit deren Schwelle
(Vorgabe 0,9) und die Untergrenze ihrer Stufe erreicht. Vor einer Eichung liegt die Untergrenze für Ablageregeln und Nachbarn bei 0,9, und der lokale Sortierer genügt nie.
`tct ventilate --calibrate` misst jede Stufe an den Ablagen, die Sie gewählt haben, und setzt daraus ihre Untergrenze.

**Kontrollstichprobe.** Zu jedem Plan, der nach den Regeln läuft, nennt telcontar einige Operationen, die Sie danach prüfen sollten (Vorgabe 10 %, mindestens 3).
`tct plan preview` und der Vermerk der Zustimmung zeigen sie. Die Stichprobe hält nichts auf.

### Eine Namensregel {#a-naming-convention}

Sie können eine Namensregel allein genehmigen, ohne Ablageplan. Ein Modell schlägt sie vor, und nur Sie stimmen zu.
Gelten schon Regeln, ändern sich nur die Benennung und die Sicherheit für das Umbenennen: Der Rest bleibt. Bestätigen
Sie danach einen Ablageplan, bleibt Ihre Namensregel, mit den Vorgaben.

Von da an gilt:

- Ein Feld zählt ab einer Sicherheit von 0,8 (Vorgabe), auch wenn ein Modell es im Dokument gelesen hat.
- `{type}` wird als Name des Typs geschrieben, in der Sprache der Basis (sonst Ihrer, sonst Englisch) zum Zeitpunkt
  des Vorschlags.
- Ein Plan nur aus Umbenennungen, die alle der Regel folgen, wartet im Modus `policy` oder `destructive_only` nicht auf
  Sie. Er wartet im Modus `always`, und wenn Ihr Administrator `always` oder `destructive_only` vorgibt.
- Ein anderer Name, ein fehlendes Feld oder ein Feld unter der Schwelle wartet immer auf Sie.

Eine früher genehmigte Namensregel behält ihre alten Bedingungen: `{type}` ist die Id des Typs, und ein von einem
Modell ausgefülltes Feld zählt nie. Genehmigen Sie sie erneut, um die neuen zu bekommen.

### Nach einer Namensregel umbenennen {#rename-by-a-convention}

**Aus einem Gespräch.** Bitten Sie den Assistenten, den Zustand der Basis zu prüfen oder die Namen zu
ordnen. Er schlägt eine einzige Regel vor. Das Formular sagt, wie viele Dokumente umbenannt würden, zeigt
bis zu drei Namen vorher und nachher und wie viele ihren Namen behalten. Sobald Sie zustimmen, benennt
telcontar sofort um: Sie müssen keinen Plan lesen. Wollen Sie eine andere Namensform, sagen Sie es, und
der Assistent schlägt neu vor. Ein Vorschlag, der auch einen Ablageplan nennt, benennt beim Zustimmen im
Formular nichts um.

**Aus der App.** Wählen Sie unter **Gespräche** den Eintrag **Den Zustand der Basis sehen**. Ein noch nicht
genehmigter Vorschlag steht auch unter **Pläne**. Die Seite des Vorschlags (auch Claude Desktop zeigt sie)
nennt Beispiele und wie viele Dokumente ihren Namen behalten. Ihre Schaltfläche heißt **Genehmigen und N
Dateien umbenennen**. Danach listet sie die unsichersten Namen zum Prüfen auf und sagt, wie man es
rückgängig macht.

In beiden Fällen warten die Umbenennungen wie jeder andere Plan auf Sie, wenn Ihre Einstellungen bei jedem
Plan fragen (Modus `always` oder eine Vorgabe Ihres Administrators).

**Von der Übersicht aus.** Ist die Regel genehmigt, sagt die **Übersicht** der App, wie viele Dateien ihr
nicht folgen. **Namenskonvention anwenden** benennt sie um und bietet dann **Rückgängig** an. Muss der Plan
auf Sie warten, öffnet die Schaltfläche ihn.

**In der Befehlszeile.** Geben Sie die Regel einmal an:

```bash
tct rename --pattern "{date:%Y-%m-%d} {title}"
```

Der Befehl zeigt einige neue Namen und wie viele Dokumente sich ändern, bittet Sie, die Regel zu genehmigen,
und benennt dann um. Er braucht Sie am Terminal; eine Option `--yes` gibt es nicht. Danach benennt
`tct rename` allein um, was der Regel noch nicht folgt. Dokumente mit fehlendem oder unsicherem Feld behalten
ihren Namen, und der Befehl sagt, wie viele. Einen Lauf nehmen Sie mit `tct undo <plan id>` zurück. Im Modus
`always` wartet der Plan auf Sie.

**Später hinzugefügte Dokumente** bekommen ihren Namen beim Ablegen: Der Plan von `tct ventilate` oder des
Assistenten verschiebt und benennt sie zusammen. Ein Dokument mit fehlendem oder unsicherem Feld wird
abgelegt und behält seinen Namen. Ein neues Dokument, das noch keinen Platz hat, bekommt seinen Namen auch,
und eines, das vor seiner Analyse abgelegt wurde, bekommt ihn bei der nächsten Ablage. Ältere Dokumente
behalten ihren: `tct rename` oder die Schaltfläche der Übersicht wendet die Regel auf die ganze Basis an.

**Eine Grenze.** Zwei Fassungen eines Dokuments mit demselben Titel bekommen nach der Regel denselben Namen,
die zweite erhält deshalb „ (2)“. Ein Versionsvermerk im alten Dateinamen geht verloren, außer das Muster
hat ein Feld dafür. `tct undo` stellt die alten Namen wieder her.

## Pläne, die Ihre eigenen Entscheidungen ausführen {#plans-that-carry-out-your-own-decisions}

In jedem Modus außer `always` braucht ein Plan keine weitere Zustimmung, wenn er nur ausführt, was Sie schon entschieden haben:

- die Mitglieder `duplicate` einer von Ihnen bestätigten Gruppe in den Papierkorb legen, oder ein Dokument, das Sie für wertlos halten;
- die Mitglieder `superseded` einer von Ihnen bestätigten Gruppe archivieren (nach `_archive/<sein Ordner>`), oder ein Dokument, das Sie als Kontext einstufen.

Telcontar vergleicht jede Operation beim Ausführen noch einmal mit Ihren Entscheidungen. Hat sich der Inhalt eines Dokuments seither geändert, wartet der Plan auf Sie. Was
ein Modell im Gespräch sagt, zählt nie als solche Entscheidung.

Bestätigen Sie eine Gruppe in einer Ansicht, erstellt und wendet telcontar diesen Plan selbst an (siehe [Gruppen](journeys.md#bundles)).

## Läufe ohne Person

`tct ventilate` und der Eintrag **Neue Dateien ablegen** stimmen nie einem Plan zu. Mit Regeln laufen die sicheren Ablagen allein, und der Rest wartet in der Prüfung auf
Sie. Siehe [Ablage](journeys.md#ventilation).
