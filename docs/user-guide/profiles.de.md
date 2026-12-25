# Profile

Ein **Profil** passt telcontar an eine Art von Dokumenten an. Es sagt, welche Dokumenttypen es gibt, welche Felder jedes Dokument haben soll, welche Rollen Personen spielen, welche
Konzepte und Wissenseinheiten zählen, wie Dateien heißen und mit welchen Vorlagen ein Ablageplan beginnt. Alles Fachliche steht dort: So dient dasselbe Programm einem Projektordner,
den Papieren eines Haushalts oder einer Forschungsbibliothek.

Ein Profil ist eine Markdown-Datei: ein YAML-Kopf (der geordnete Teil) und ein Markdown-Text (freie Regeln, die das Modell vor der Analyse eines Dokuments liest). Jeder Schlüssel steht
in der [Referenz des Schemas](../reference/profile-schema.md).

## Mitgelieferte Profile

| Id | Für | Pflichtfelder | Vorlagen für Ablagepläne |
|---|---|---|---|
| `generic` (Vorgabe) | jeden Ordner: Berichte, Protokolle, Präsentationen, Tabellen, Briefe, Verträge, Rechnungen, Formulare | `title`, `type`, `summary` | keine |
| `is_it_project` | ein IT-Projekt: Entscheidungen, Lenkungsausschüsse, Arbeitsdokumente, Kommunikation | `title`, `type`, `summary`, `purpose` | `by_process`, `by_work_package` |
| `personal_files` | Papiere des Haushalts: Rechnungen, Verträge, Kontoauszüge, Gehaltszettel, Steuer, Gesundheit | `title`, `type`, `summary`, `purpose` | `by_life_domain` |
| `research_papers` | eine Forschungsbibliothek: Artikel, Vorabdrucke, Dissertationen, Übersichten, Datensätze | `title`, `type`, `summary`, `purpose` | `by_activity` |

`purpose` sagt, warum das Dokument im Ordner liegt. Die [Wissensstufe](how-it-works.md#knowledge-levels) eines Dokuments hängt von den Pflichtfeldern seines Profils ab.

## Ein Profil wählen

Wählen Sie es beim Anlegen der Basis:

```bash
tct init <ordner> --profile is_it_project
```

Der Einrichtungsassistent und das Formular **Einen Ordner hinzufügen** der App bieten dieselbe Liste. Ein Administrator kann sie begrenzen
([Einsatz im Unternehmen](enterprise.md)).

## Ein Profil an eine Basis anpassen

Eine Basis kann ein eigenes Profil haben, `.tct/profile.md`. Meist **erweitert** es ein mitgeliefertes und nennt nur, was anders ist:

```markdown
---
schema: 1
id: my_project
version: 1
extends: is_it_project
document_types:
  - { id: test_report, label: { en: "Test report", de: "Testbericht" } }
---

## Regeln

- Ein Testbericht wird nach dem Datum der Testreihe abgelegt.
```

Die Basis nutzt es, wenn ihre `.tct/kb.toml` `profile = "local"` sagt.

Am einfachsten geht es in der App: **Einstellungen → Profil dieser Basis bearbeiten**. Sie zeigt ein Formular für den Kopf und ein Textfeld für den Text. Bei einer Basis mit
mitgeliefertem Profil legt das Speichern eine `.tct/profile.md` an, die es erweitert, und die Basis wechselt dorthin. Ein Profil mit einem Fehler wird abgelehnt, mit dem Ort jedes
Fehlers, und nichts wird geschrieben.

### Ein Profil mit dem Assistenten vorbereiten {#prepare-with-assistant}

Der Assistent kann die Dokumenttypen und Felder vorschlagen, die zu Ihren Dokumenten passen. In der App öffnen Sie **Gespräche**, wählen **Ein Profil vorbereiten**, dann
**Senden**. In einem anderen KI-Assistenten starten Sie den Prompt `profile` oder bitten darum. Eine Erkundung der Basis vorab gibt ein besseres Ergebnis.

Er liest eine kleine Stichprobe und prüft seinen Entwurf, kann ihn aber nicht speichern. In der App klicken Sie auf **Profil öffnen**: Der Editor zeigt den Entwurf. Lesen Sie ihn,
dann **Profil speichern**: Vorher ändert sich nichts. In einem anderen Client gibt er Ihnen den Entwurf, den Sie im selben Editor eingeben und speichern.

Schon analysierte Dokumente behalten ihre Werte. Um sie mit den neuen Typen erneut zu lesen, bitten Sie den Assistenten, oder starten Sie
`tct analyze --reproduce-by "*tct-analyse-document@*" --run`. Alle Felder werden neu erstellt, zu den vollen Kosten.

Die Datei ist einfacher Text: Ein Assistent, der Dateien schreiben kann (zum Beispiel Claude Code), kann sie also auch direkt ändern. Telcontar prüft den Text dann nicht: Öffnen Sie
danach den Profil-Editor und speichern Sie, er zeigt jeden Fehler mit seinem Ort.

Die Profildatei reist mit dem Ordner, wie der Rest von `.tct/`.

### Wenn Sie ein Feld ändern

Jedes Feld hat eine eigene `version`. Erhöhen Sie sie von Hand, wenn sich die **Bedeutung** des Feldes ändert: Werte nach der alten Bedeutung werden `stale`, und `tct status` zählt sie.
Eine Änderung nur der Wichtigkeit macht nichts veraltet.

## Profile aus telcontar 1.x

Profile von 1.x waren TOML-Dateien. So wandeln Sie eines um:

```bash
tct profile convert my_profile.toml --output profile.md
```

Die drei Profile von 1.x sind schon umgewandelt: `is_it_project`, `personal_files` und `research_papers`.
