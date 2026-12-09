# Eigene kubix-Aufgaben erstellen

In **kubix** steuern Schülerinnen und Schüler die Figur *Kubi* mit Python durch
eine Würfelwelt. Mit dem **Aufgaben-Builder** in Koalino bauen Sie dafür eigene
Aufgaben, ganz ohne Programmieren: Sie zeichnen die Welt, legen das Ziel fest und
schreiben den Auftrag. Koalino erzeugt daraus

- eine **Aufgabendatei** (`…kubix.json`) mit Welt, Ziel und Texten,
- eine **Programm-Vorlage** (`Aufgabe_….py`), in der die Schülerinnen und
  Schüler ihr Programm schreiben, und
- ein **Arbeitsblatt** (`Aufgabe_….md`) mit Auftrag und Tipps.

`pruefe()` sagt den Schülerinnen und Schülern am Ende, ob sie die Aufgabe gelöst
haben und was noch fehlt.

Als durchgehendes Beispiel dient die Aufgabe **„Über den Fluss“**: Kubi schiebt
einen Holzblock ins Wasser, benutzt ihn als Floß und erreicht das goldene Feld.

![So sieht die Beispielwelt in kubix aus.](bilder/kubix/kubix_welt.png){width=45%}

## Überblick: In fünf Schritten zur Aufgabe

1. Builder öffnen: *Python → 🧱 kubix-Aufgabe erstellen …*
2. **Welt bauen** (Reiter 1): Größe, Boden, Blöcke, Kubis Startfeld, Ziel-Feld
3. **Aufgabe beschreiben** (Reiter 2): Titel, Auftrag, Tipps, Ziele, Musterlösung
4. **Musterlösung testen**
5. **Speichern** und **Vorlage + Arbeitsblatt anlegen**

Ein gespeicherter Stand lässt sich jederzeit mit **Öffnen …** wieder laden und
weiterbearbeiten.

---

## Schritt 1: Die Welt bauen

![Reiter „Welt bauen“: links die Werkzeuge, in der Mitte die Welt von oben, rechts die Vorschau.](bilder/kubix/builder_welt.png)

### Größe

Oben stellen Sie **Breite (x)**, **Tiefe (y)** und **max. Höhe** ein. Die
maximale Höhe zählt den Boden mit: Bei 6 passen auf ein Feld der Boden und
5 Blöcke. Für Türme oder Treppen die Höhe größer wählen.

### Werkzeuge

| Werkzeug | Wirkung |
|---|---|
| Material (Gras, Erde, Stein, Sand, Holz, Ziegel, Schnee, Gold, Wasser) | legt einen **Block** auf das Feld; jeder Klick stapelt einen weiteren |
| **als Boden setzen** (Haken unter den Werkzeugen) | ersetzt stattdessen den **Boden** des Feldes; so entstehen Wasser, goldene Zielfelder, Sand- oder Schneeflächen |
| **Abbauen** | nimmt den obersten Block weg |
| **Kubi** | setzt Kubis Startfeld; ein Klick auf Kubi **dreht** die Blickrichtung |
| **🎯 Ziel-Feld** | öffnet ein Menü für Ziele auf diesem Feld (siehe Schritt 2) |

Bedienung:

- **Klicken** wendet das Werkzeug an, **mit gedrückter Maustaste ziehen**
  über mehrere Felder.
- **Rechtsklick** nimmt den obersten Block weg.
- Ein Werkzeug lässt sich auch **direkt auf ein Feld ziehen**.
- **⌘Z** (Mac) bzw. **Strg+Z** (Windows) macht den letzten Schritt rückgängig.
- Die Zahl auf einem Block zeigt, wie viele Blöcke dort gestapelt sind.
- Fährt man mit der Maus über ein Feld, steht unter der Welt, was dort liegt.

### Koordinaten und Richtungen

Die Welt wird **von oben** gezeigt. Feld (0|0) liegt links oben; `x` wächst nach
rechts, `y` nach unten.

| Richtung | im Builder | bedeutet |
|---|---|---|
| `osten` | → | x wird größer |
| `westen` | ← | x wird kleiner |
| `sueden` | ↓ | y wird größer |
| `norden` | ↑ | y wird kleiner |

Im kubix-Fenster ist die Welt **schräg von der Seite** zu sehen (norden zeigt
dort nach rechts oben). Die **Vorschau** rechts zeigt genau dieses Bild und
aktualisiert sich nach jeder Änderung.

### Was Kubi kann (zum Planen der Welt)

| Befehl | Wirkung |
|---|---|
| `figur.gehe(n)` | n Felder vorwärts; eine Stufe hinauf oder hinunter geht, Wasser nicht |
| `figur.drehe_links()`, `figur.drehe_rechts()` | Drehung um 90° |
| `figur.baue("stein")` | Block auf das Feld vor Kubi |
| `figur.baue_ab()` | obersten Block vor Kubi entfernen (der Boden bleibt) |
| `figur.schiebe()` | **einen** Holzblock vor Kubi ein Feld weiterschieben; Kubi bleibt stehen. Ins Wasser geschoben wird er zum **Floß** |
| `figur.sage("Hallo")` | Sprechblase |
| `figur.vorne_frei()`, `figur.hoehe_vorne()`, `figur.hoehe_hier()`, `figur.material_vorne()` | Abfragen für `if` und `while` |

Damit lassen sich Hindernisse gezielt einbauen: Wasser zwingt zum Bauen oder
Schieben, Stufen höher als eins zwingen zum Abbauen oder Umgehen.

---

## Schritt 2: Die Aufgabe beschreiben

![Reiter „Aufgabe beschreiben“: links die Texte fürs Arbeitsblatt, rechts Ziel und Musterlösung.](bilder/kubix/builder_aufgabe.png)

### Texte für das Arbeitsblatt

| Feld | Inhalt |
|---|---|
| **Titel** | Überschrift, z. B. „Über den Fluss“. Daraus entsteht auch der Dateiname (`ueber_den_fluss.kubix.json`). |
| **Baustein** | welcher Programmier-Baustein geübt wird, z. B. „Schleife (for)“; steht auf dem Arbeitsblatt |
| **Auftrag** | der Auftrag in **Markdown**: `**fett**`, Listen, Codebeispiele mit ` ```python … ``` ` |
| **Tipps** | ein Tipp pro Zeile. Sie stehen auf dem Arbeitsblatt; `pruefe()` zeigt bei einem Fehlversuch den **ersten** Tipp |
| **Programm muss enthalten** | Haken bei Schleife, Bedingung oder eigener Funktion. Fehlt der Baustein im Schülerprogramm, gilt die Aufgabe als **nicht** gelöst, auch wenn Kubi am Ziel ist |

### Ziele

Eine Aufgabe braucht **mindestens ein Ziel**. Gibt es mehrere, müssen am Ende
**alle** erfüllt sein. Ziele auf Feldern legt man am schnellsten im Reiter
*Welt bauen* mit dem Werkzeug 🎯 an: Klick auf das Feld, dann im Menü wählen.
Alle Ziele gehen auch über **＋ Ziel …** im Reiter *Aufgabe beschreiben*.

| Ziel | erfüllt, wenn … |
|---|---|
| Kubi steht auf einem Feld | Kubi am Ende auf diesem Feld steht. Der Builder bietet an, das Feld golden zu machen, damit man das Ziel sieht. |
| Oberster Block eines Feldes ist aus … | dort am Ende ein Block aus diesem Material oben liegt (z. B. „baue eine Brücke aus Holz“) |
| Auf einem Feld liegen n Blöcke | dort am Ende genau so viele Blöcke liegen (0 = „räume das Feld frei“) |
| Kubi sagt am Ende … | `sage(...)` zuletzt genau diesen Text hatte (z. B. ein gezähltes Ergebnis) |
| Kubi schaut am Ende nach … | Kubi am Ende in diese Richtung blickt |

Jedes Ziel kann einen **eigenen Hinweis** bekommen. Lässt man ihn leer, erklärt
kubix selbst, was noch nicht stimmt, z. B.
*„Kubi steht auf Feld (4|1). Das Ziel ist das goldene Feld (5|1).“*

Ziele im Raster sind **rot gestrichelt** umrandet.

### Musterlösung und Test

In das Feld **Musterlösung** kommt nur der Teil, den die Schülerinnen und Schüler
selbst schreiben, also ohne `import`, `aufgabe(…)` und `pruefe()`:

```python
for i in range(2):
    figur.schiebe()
    figur.gehe()
figur.gehe(3)
```

**▶ Musterlösung testen** lässt kubix die Aufgabe im Hintergrund durchspielen
(das dauert einige Sekunden). Geprüft wird zweierlei:

- Die **Musterlösung löst** die Aufgabe.
- Ein **leeres Programm löst sie nicht**. Sonst wäre das Ziel schon zu Beginn
  erfüllt.

Das Ergebnis erscheint als farbiges Feld unter dem Knopf: grün bei Erfolg, rot
mit dem genauen Grund. Die Musterlösung kommt **nicht** auf das Schüler-Blatt.

---

## Schritt 3: Speichern, Vorlage und Arbeitsblatt anlegen

**Speichern** legt die Aufgabendatei an, standardmäßig im Sketchbook im Ordner
`kubix_aufgaben`. Vorher prüft der Builder, ob Titel und Ziel vorhanden sind.

**📄 Vorlage + Arbeitsblatt anlegen** speichert, testet die Musterlösung noch
einmal und legt **neben der Aufgabendatei** an:

| Datei | für wen |
|---|---|
| `ueber_den_fluss.kubix.json` | die Aufgabe selbst (Welt, Ziel, Texte) |
| `Aufgabe_ueber_den_fluss.py` | Programm-Vorlage für die Schülerinnen und Schüler |
| `Aufgabe_ueber_den_fluss.md` | Arbeitsblatt |

Koalino öffnet anschließend die Vorlage im Editor und zeigt das Arbeitsblatt
an. Mit dem Haken **Arbeitsblatt mit Lösung (Lehrkraft)** enthält das
Arbeitsblatt zusätzlich die Musterlösung (zum Ausdrucken für sich selbst).

> **Wichtig:** Eine schon vorhandene Vorlage (`Aufgabe_….py`) wird **nie
> überschrieben**, damit kein Schülerprogramm verloren geht. Soll sie neu
> entstehen, die alte Datei vorher löschen oder umbenennen. Arbeitsblatt und
> Aufgabendatei werden dagegen aktualisiert.

---

## Der Programmrumpf: So rufen die Schülerinnen und Schüler die Aufgabe auf

Die erzeugte Vorlage `Aufgabe_ueber_den_fluss.py` sieht so aus:

```python
from kubix import aufgabe, pruefe

figur = aufgabe("ueber_den_fluss.kubix.json")

# Dein Programm:


pruefe()
```

Zeile für Zeile:

| Zeile | Bedeutung |
|---|---|
| `from kubix import aufgabe, pruefe` | holt die beiden Befehle aus kubix |
| `figur = aufgabe("ueber_den_fluss.kubix.json")` | lädt die Aufgabendatei, baut die Welt, öffnet das kubix-Fenster und gibt Kubi als `figur` zurück |
| `# Dein Programm:` | hier schreiben die Schülerinnen und Schüler ihre Befehle, alle mit `figur.` davor |
| `pruefe()` | prüft am Ende das Ergebnis und meldet es |

Ein fertiges Schülerprogramm:

```python
from kubix import aufgabe, pruefe

figur = aufgabe("ueber_den_fluss.kubix.json")

# Dein Programm:
for i in range(2):
    figur.schiebe()
    figur.gehe()
figur.gehe(3)

pruefe()
```

Gestartet wird wie jedes Python-Programm mit **▶ Starten**. In der Konsole
erscheint:

```
Über den Fluss  (Schleife (for))
✓ „Über den Fluss“ geschafft!
```

Kubi sagt dazu im Fenster „Geschafft!“. Ist die Aufgabe noch nicht gelöst,
nennt `pruefe()` den Grund und den ersten Tipp:

```
✗ Noch nicht ganz: Kubi steht auf Feld (4|1). Das Ziel ist das goldene Feld (5|1).
  Tipp: Nach dem Schieben steht Kubi noch an derselben Stelle.
```

Ist bei *Programm muss enthalten* ein Baustein angehakt, wird **zuerst** dieser
geprüft. Wer Kubi ohne Schleife ans Ziel bringt, liest:

```
✗ Noch nicht ganz: Dein Programm soll eine Schleife (for oder while) benutzen.
```

### Die Aufgabendatei muss neben dem Programm liegen

`aufgabe("…kubix.json")` sucht die Datei **im selben Ordner wie das
Schülerprogramm**. Fehlt sie dort, erscheint:

```
Die Aufgabendatei „ueber_den_fluss.kubix.json“ gibt es nicht.
Sie muss im selben Ordner liegen wie dein Programm.
```

Geben Sie deshalb immer **beide Dateien zusammen** weiter: die Vorlage `.py`
**und** die Aufgabendatei `.kubix.json`, dazu das Arbeitsblatt.

### Die mitgelieferten Aufgaben

Für die Aufgaben, die in kubix schon eingebaut sind (*Python → 🧊 kubix-Aufgaben …*),
steht statt des Dateinamens einfach die **Nummer**. Eine Aufgabendatei ist dann
nicht nötig:

```python
from kubix import aufgabe, pruefe

figur = aufgabe(3)

# Dein Programm:

pruefe()
```

---

## An die Klasse verteilen

1. Den Ordner mit den drei Dateien (`.kubix.json`, `Aufgabe_….py`,
   `Aufgabe_….md`) über das übliche Verfahren der Schule weitergeben
   (Tauschordner, Lernplattform, USB-Stick).
2. Die Schülerinnen und Schüler öffnen **`Aufgabe_….py`** in Koalino. Die
   Aufgabendatei bleibt im selben Ordner, wird aber nicht geöffnet.
3. Das Arbeitsblatt `Aufgabe_….md` lässt sich in Koalino als Vorschau ansehen
   oder ausdrucken.

Voraussetzung ist ein aktuelles **kubix** im Python, mit dem Koalino die
Programme startet (in den Koalino-Downloads enthalten). Meldet der Builder
„Diese kubix-Version kennt noch keine Aufgabendateien“, bietet er die
Aktualisierung gleich an. Meldet ein Schülerprogramm „Diese Aufgabendatei hat
Version … Bitte kubix aktualisieren.“, kubix auf diesem Rechner aktualisieren
(siehe kubix-README, *Aktualisieren*).

---

## Häufige Fragen und Probleme

| Problem | Lösung |
|---|---|
| **„Die Aufgabe braucht mindestens ein Ziel.“** | Im Reiter *Welt bauen* mit 🎯 auf ein Feld klicken oder im Reiter *Aufgabe beschreiben* **＋ Ziel …** wählen. |
| **Test meldet: „Die Musterlösung löst die Aufgabe nicht …“** | Die Meldung nennt, wo Kubi stattdessen steht. Häufig ein Feld zu kurz gezählt oder die Blickrichtung am Start falsch: Kubi im Builder anklicken dreht ihn. |
| **Test meldet, ein leeres Programm löse die Aufgabe schon** | Das Ziel ist schon zu Beginn erfüllt, z. B. Kubi startet auf dem Zielfeld oder die geforderte Blockzahl liegt schon. Startfeld oder Ziel ändern. |
| **Ein Block lässt sich nicht stapeln** | Das Feld hat die **max. Höhe** erreicht. Oben größer einstellen. |
| **Wasser oder goldenes Feld erscheint als Block statt als Boden** | Haken **als Boden setzen** setzen und erneut auf das Feld klicken. |
| **Neue Vorlage erscheint nicht** | Eine vorhandene `Aufgabe_….py` wird nie überschrieben. Alte Datei löschen oder umbenennen. |
| **„Die Aufgabendatei … gibt es nicht.“** beim Schüler | Die `.kubix.json` liegt nicht im selben Ordner wie das Programm. |
| **`schiebe()` meldet einen Fehler** | Vor Kubi muss genau **ein Holzblock** liegen, Kubi muss auf Bodenhöhe stehen und dahinter muss ein freies Feld sein. |

## Für Fortgeschrittene: Aufgabendatei ohne Builder

Die `.kubix.json` ist eine gewöhnliche Textdatei und lässt sich auch von Hand
schreiben oder ändern. Den Aufbau beschreibt die Anleitung im kubix-Projekt
(`docs/eigene_aufgaben.md`, Abschnitt *Weg 3*). Dort steht auch, wie eine
Aufgabe fest in die kubix-Sammlung aufgenommen wird. Hilfreich sind die
Befehle für die Kommandozeile:

```
python -m kubix teste  ueber_den_fluss.kubix.json            # Musterlösung ausprobieren
python -m kubix bild   ueber_den_fluss.kubix.json welt.png   # Bild der Startwelt
python -m kubix export ueber_den_fluss.kubix.json ./klasse   # Vorlage + Arbeitsblatt
python -m kubix export ueber_den_fluss.kubix.json ./klasse --loesung   # … mit Lösung
```
