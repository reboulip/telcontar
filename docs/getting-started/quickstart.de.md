# Schnellstart

Diese Seite führt Sie von einer frischen [Installation](installation.md) zu einem ersten Plan in Ihrem eigenen Ordner.

Es gibt drei Wege, telcontar zu nutzen. Sie teilen dieselben Basen: Beginnen Sie mit einem und machen Sie mit einem anderen
weiter.

| Weg | Für Sie, wenn | Sie brauchen |
|---|---|---|
| **Ihr KI-Assistent** (Claude Code, Claude Desktop, VS Code, opencode …) | Sie schon mit einem arbeiten: Sie fragen, er handelt mit den Werkzeugen von telcontar | das Modell des Assistenten |
| **Die telcontar-App** | Sie Seiten und Knöpfe wollen und kein anderes Programm | nichts, um zu sehen und zu entscheiden; einen Modellschlüssel für den Dialog |
| **Die Befehlszeile** | Sie das Terminal mögen oder Skripte schreiben | nichts |

## 1. Einrichten

Öffnen Sie **Telcontar** im Windows-Startmenü, oder starten Sie `tct app`: Beim ersten Mal zeigt die App den
Einrichtungsassistenten. `tct setup` stellt dieselben Fragen im Terminal. Sie können jeden Schritt überspringen und später neu
beginnen (**Einstellungen → Einrichtung erneut starten**).

1. **Sprache**: Englisch, Französisch oder Deutsch.
2. **KI-Assistenten**: die auf diesem Computer gefundenen. Jeder gewählte bekommt den MCP-Server von telcontar und seine Skills
   ([Assistenten](../user-guide/runtimes.md)).
3. **Rechtsklick-Menü** (nur Windows): ein Telcontar-Menü auf den Ordnern im Windows-Explorer
   ([Installation](installation.md#explorer-menu)).
4. **Ihr Modell** der App: ein OpenAI-kompatibler Dienst, ein Modell und ein Schlüssel. Der Schlüssel kommt in den
   Schlüsselbund des Systems, nie in eine Datei. Überspringen Sie den Schritt, wenn Sie nur einen KI-Assistenten nutzen.
5. **Lokale Modelle** (freiwillig): jedes Modell mit Größe, Tempo, Qualität und Lizenz
   ([Lokale Modelle](../user-guide/local-inference.md)).
6. **Eine erste Basis**: ein Ordner und eine Art von Dokumenten. Eine **Basis** ist ein Ordner, den telcontar kennt. Der Assistent
   scannt sie und schätzt, was eine erste Erkundung kostet.
7. **Prüfung**: Jeder verbundene Assistent hat seinen Eintrag, die lokalen Modelle sind heil, das Modell antwortet.

Der Assistent zeigt jede Änderung, bevor er sie macht. Ihre Dateien bleiben, wo sie sind: Telcontar legt nur einen Ordner `.tct/`
daneben an.

!!! tip "Sie kommen von telcontar 1.x"
    Wenn Sie einen Ordner öffnen, den 1.x geordnet hat, bietet telcontar die Migration an: Sagen Sie ja, und es übernimmt, was 1.x
    wusste. Kein Dokument wird verschoben, nichts wird gelöscht. `tct migrate <ordner> --dry-run` zeigt vorher das Ergebnis. Auch
    der Einrichtungsassistent beginnt mit dem Modell und dem Schlüssel von 1.x.

## 2. Den Ordner erkunden

Die Erkundung sagt, worum es im Ordner geht, und liest dabei so wenig wie möglich: eine kleine Stichprobe (als Vorgabe 10 % der
Dokumente, höchstens 30 je Runde). Der Assistent sagt, was er vom Ordner hält, und bittet Sie, zu bestätigen oder zu berichtigen.
Ihre Antworten werden zum **Steckbrief** der Basis, in einem markierten Block der `README.md` an der Wurzel des Ordners. Eine
`README.md`, die schon da war und keine Marken von telcontar hat, bleibt unberührt.

=== "Ihr KI-Assistent"

    Bitten Sie: „Erkunde diesen Ordner mit telcontar“. In Claude Code können Sie auch den Prompt `/mcp__telcontar__discover`
    starten.

=== "Die App"

    Öffnen Sie die Basis, dann **Gespräche**. Wählen Sie **Die Basis erkunden**, dann **Senden**. Das nutzt das Modell aus dem
    Einrichtungsassistenten oder den Einstellungen.

    ![Der Bereich Gespräche in der App, hier auf Englisch](../assets/screenshots/dialogue.png)

=== "Die Befehlszeile"

    ```bash
    cd "C:\Users\ich\Documents\Projekt"
    tct init        # falls der Assistent den Ordner nicht zur Basis gemacht hat
    tct scan        # die Bestandsaufnahme: Dateien, Daten, Eigenschaften; ohne Modell
    tct status
    ```

    Eine Erkundung braucht ein Modell: Machen Sie sie in Ihrem Assistenten oder in der App. Unter Windows geht auch ein Rechtsklick
    auf den Ordner: **Telcontar → Diesen Ordner erkunden** (mit dem Menü aus der Einrichtung, oder nach `tct install explorer`).

## 3. Sehen, wo die Basis steht

=== "Ihr KI-Assistent"

    Fragen Sie: „Wo steht diese Basis?“, oder bitten Sie „prüfe diese Basis“ für Kopien, alte Fassungen, offene Widersprüche, Ablage,
    lange Pfade und Namen.

=== "Die App"

    Die **Übersicht** sagt, was auf Ihre Entscheidung wartet, was als Nächstes nützt, und wie weit Sie den Dokumenten trauen können.

    ![Die Übersicht in der App, hier auf Englisch](../assets/screenshots/dashboard.png)

=== "Die Befehlszeile"

    ```bash
    tct status
    tct check       # Kopien, alte Fassungen, Widersprüche, Ablage, Namen
    ```

    ```text
    Base « Project »  profile generic, 165 documents tracked
    ╭─────────────┬────────────────────────────────────────────────────────────────────────╮
    │ Files       │ new 8       unchanged 130   modified 5   moved 10   missing 5          │
    │             │ ignored 7   duplicate 18                                               │
    ├─────────────┼────────────────────────────────────────────────────────────────────────┤
    │ Knowledge   │ L0 0       L1 153       L2 0            L3 0        L4 0   stale 0     │
    │             │ failed 0   excluded 0   quarantined 0   trashed 0                      │
    ├─────────────┼────────────────────────────────────────────────────────────────────────┤
    │ Reliability │ all 29 %      title 54 %   type 0 %   summary 0 %   date 59 %          │
    │             │ author 56 %                                                            │
    ╰─────────────┴────────────────────────────────────────────────────────────────────────╯
    Suggestion: analyse the 8 new documents
    Suggestion: review the 18 duplicates → tct duplicates
    ```

    Im Ordner finden die Befehle die Basis selbst. Von anderswo geben Sie `--kb <ordner>` an. Die Befehlszeile antwortet auf Englisch.

- **Files**: was der letzte Scan sah, wie `git status`.
- **Knowledge**: was telcontar über jedes Dokument weiß, von `L0` (erfasst) bis `L4` (von Ihnen bestätigt). Siehe
  [So funktioniert es](../user-guide/how-it-works.md#knowledge-levels).
- **Reliability**: wie sicher die bekannten Felder sind.

## 4. Ihr erster Plan

Jede Änderung an Ihren Dateien ist ein **Plan**. Sie sehen ihn, bevor er läuft. Beginnen Sie mit den Kopien: Bitten Sie Ihren
Assistenten, „diese Basis zu prüfen“, oder wählen Sie **Den Zustand der Basis sehen** im Bereich Gespräche der App. Er nennt die gleichen
Dateien und schlägt einen Plan vor, der die überzähligen in den Papierkorb legt. Eine Kopie jeder Datei bleibt.

=== "Ihr KI-Assistent"

    Er zeigt ein Formular oder den Plan als Seite. Vor Ihrem Ja läuft nichts.

=== "Die App"

    Öffnen Sie **Pläne**, dann den Plan: was wohin kommt, dann **Genehmigen und anwenden** oder **Ablehnen**.

    ![Ein Plan in der App, hier auf Englisch](../assets/screenshots/plan.png)

=== "Die Befehlszeile"

    ```bash
    tct plan preview <plan_id>    # die Änderungen, die Prüfungen, ob Ihre Zustimmung nötig ist
    tct plan approve <plan_id>    # fragt nach Ihrer Zustimmung (Vorgabe: nein)
    tct plan apply <plan_id>
    ```

Die Kopien kommen in den Papierkorb, `.tct/bin/<plan_id>/` in der Basis. Nichts wird gelöscht. Um den Plan zurückzunehmen: im
**Journal** der App, oder `tct undo`.

## Wie es weitergeht

- Die Abläufe: [Erkundung, Gespräche, Ablageplan, Ablage, Gruppen, Bewertung, Zustandsprüfung](../user-guide/journeys.md).
- Wann ein Plan ohne Frage läuft: [Zustimmung und Regeln](../user-guide/approval-policy.md).
- Wo die Einstellungen liegen: [Konfiguration](configuration.md).
