# Lokale Modelle

Telcontar kann die kleinen, wiederholten Aufgaben mit kleinen Modellen auf Ihrem Prozessor erledigen: zum Beispiel Personen, Organisationen und personenbezogene Daten in
jedem Dokument finden. Nichts verlässt den Computer.

Das ist freiwillig. Ohne sie gehen diese Aufgaben an das Modell Ihres Assistenten, und das kostet mehr.

## Installieren

- **Windows-Pakete** (MSI, Zip): Der Code ist dabei.
- **uv:** Installieren Sie den Zusatz `local`: `uv tool install "telcontar[local]"`. Er bringt ONNX Runtime und einen Textzerleger mit, nicht PyTorch.

Die Gewichte der Modelle stecken in keinem Paket. Laden Sie sie mit dem Einrichtungsassistenten, oder:

```bash
tct models list               # jedes Modell: Aufgaben, Lizenz, Herausgeber, Größe, installiert oder nicht
tct models pull --dry-run     # was geladen würde, und wie viel
tct models pull               # laden (alle, oder die genannten)
tct models verify             # die installierten Dateien erneut prüfen
```

`tct models pull` prüft zuerst den freien Platz und dann jede Datei gegen die SHA-256, die in telcontar steht. Es warnt, wenn der Computer weniger als das Doppelte des
Speichers hat, den ein Modell braucht.

## Die Modelle

| Modell | Aufgaben | Größe |
|---|---|---|
| `gliner25-multi-int4` | `entities` (Personen, Organisationen, Daten) und `pii` (E-Mail, Telefon, IBAN, Person) | etwa 260 MB |
| `gliner25-decide-q8` | `classify` (Dokumenttyp, Stufe 3 der Ablage) und `prequalify` | etwa 365 MB |

Beide sind GLiNER2.5-Modelle von Fastino (USA) auf einer Grundlage von Microsoft (USA), unter der Lizenz Apache-2.0. Sie laufen nur auf dem Prozessor, mit zwei Threads, auch
unter Windows ARM64. In 2.0 gibt es kein Embedding-Modell und kein größeres lokales Modell.

**Tempo und Qualität** (an künstlichen Dokumenten gemessen, also nur ein Anhalt): Das Modell für Entitäten liest auf einem Laptop etwa 0,25 bis 0,5 Dokumente zu 1.000 Token je
Sekunde, mit einem Micro-F1 von 0,88 bis 0,94. Beide Modelle zusammen bleiben unter 2 GB Speicher. Den Typ eines Dokuments erkennt das lokale Modell schlechter: Diese Aufgabe ist
als Vorgabe aus.

## Wo jede Aufgabe läuft

Jede Aufgabe ist `local` oder `runtime`. Sie legen das einmal fest, in `config.toml` oder in den Einstellungen der App, nie je Dokument.

| Aufgabe | Vorgabe | Lokales Modell |
|---|---|---|
| `entities` | `local` | `gliner25-multi-int4`; es findet auch die Namen, die das Verdecken braucht |
| `pii` | `local` | `gliner25-multi-int4` |
| `pair_presort` | `local` | keines nötig (noch ungenutzt) |
| `classify` | `runtime` | `gliner25-decide-q8`: der Typ bei der Analyse, und Stufe 3 der Ablage (einzuschalten) |
| `prequalify` | `runtime` | `gliner25-decide-q8` |
| `summarise` | `runtime` | keines: immer der Assistent |
| `extract_ku` | `runtime` | keines: immer der Assistent |

```toml
[routing]
classify = "local"     # den lokalen Sortierer einschalten
```

Eine Aufgabe auf `local`, deren Modell oder Zusatz fehlt, läuft über den Assistenten, und der Bericht sagt es. Jedes Feld nennt das Modell, das es erzeugt hat: Ein Wechsel macht
nur die Arbeit des alten neu.

## Downloads und Spiegel

Die Gewichte kommen von Hugging Face, in einer festen Fassung. Eine Firma kann einen internen Spiegel nutzen, der wie Hugging Face aufgebaut ist (ein Ordner `file://` geht auch):

```toml
[models]
mirror = "https://mirror.example.com/hf"
```

Wo eine Firma Hugging Face sperrt, ist der Spiegel der Weg: Kein Paket, auch nicht `telcontar[local]`, enthält die Gewichte.

Ein Administrator kann den Spiegel vorgeben oder lokale Modelle für alle abschalten ([Einsatz im Unternehmen](enterprise.md)).
