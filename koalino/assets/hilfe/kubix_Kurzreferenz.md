# kubix – Kurzreferenz

kubix ist eine Würfelwelt mit der Figur **Kubi**. Du schreibst Befehle von oben nach unten,
das Fenster zeigt, was passiert. Aufgaben findest du unter *Python → kubix-Aufgaben …*

## Erstes Programm

```python
from kubix import Figur

figur = Figur()
figur.gehe(3)
figur.drehe_rechts()
figur.baue("stein")
figur.sage("Fertig!")
```

## Bewegen und Bauen

| Befehl | Was passiert |
|---|---|
| `figur.gehe(3)` | 3 Felder nach vorne (ohne Zahl: 1 Feld). Eine Stufe hinauf oder hinunter geht. |
| `figur.drehe_links()` | Vierteldrehung nach links |
| `figur.drehe_rechts()` | Vierteldrehung nach rechts |
| `figur.baue("holz")` | Block auf das Feld **vor** der Figur setzen (ohne Angabe: Stein) |
| `figur.baue_ab()` | Obersten Block vor der Figur wegnehmen |
| `figur.schiebe()` | Einen einzelnen Holzblock vor der Figur ein Feld weiterschieben |
| `figur.sage("Hallo", 2)` | Sprechblase für 2 Sekunden |

## Fragen (für `if` und `while`)

| Abfrage | Antwort |
|---|---|
| `figur.vorne_frei()` | `True`, wenn die Figur einen Schritt nach vorne gehen kann |
| `figur.hoehe_vorne()` | Anzahl der Blöcke auf dem Feld vor der Figur |
| `figur.hoehe_hier()` | Anzahl der Blöcke unter der Figur |
| `figur.material_vorne()` | Material des obersten Blocks vorne, z. B. `"wasser"` |
| `figur.blickrichtung` | `"norden"`, `"osten"`, `"sueden"` oder `"westen"` (ohne Klammern) |

```python
from kubix import Figur

figur = Figur()
while figur.vorne_frei():
    figur.gehe()
if figur.material_vorne() == "wasser":
    figur.baue("holz")
```

## Aufgaben lösen

| Befehl | Was passiert |
|---|---|
| `figur = aufgabe(3)` | Baut die Welt von Aufgabe 3 auf und gibt dir die Figur |
| `figur = aufgabe("meine.kubix.json")` | Dasselbe mit einer selbst erstellten Aufgabendatei |
| `pruefe()` | Prüft am Ende, ob die Aufgabe gelöst ist |

```python
from kubix import aufgabe, pruefe

figur = aufgabe(1)
# … hier stehen deine Befehle …
pruefe()
```

## Eigene Welt bauen

| Befehl | Was passiert |
|---|---|
| `welt = Welt(8, 6)` | Neue Welt mit 8 × 6 Feldern (ohne Angabe: 10 × 10) |
| `figur = Figur(welt, x=0, y=0, richtung="osten")` | Figur an einer Stelle aufstellen |
| `welt.fuelle("sand")` | Boden der ganzen Welt aus Sand |
| `welt.stapel(2, 3, "stein", 2)` | 2 Steinblöcke auf das Feld x = 2, y = 3 |
| `welt.screenshot("bild.png")` | Bild der Welt speichern |
| `pause(1)` | 1 Sekunde warten |

```python
from kubix import Welt, Figur

welt = Welt(8, 6)
welt.stapel(3, 0, "ziegel", 2)
figur = Figur(welt)
figur.gehe(2)
```

## Materialien und Richtungen

**Materialien:** `gras`, `erde`, `stein`, `sand`, `holz`, `ziegel`, `schnee`, `gold`, `wasser`

**Richtungen:** `norden` (rechts oben), `osten` (rechts unten), `sueden` (links unten), `westen` (links oben)

## Gut zu wissen

- Höher als eine Stufe kommt Kubi nicht hinauf, tiefer als eine Stufe nicht hinunter.
- Auf Wasser kann Kubi nicht gehen – baue eine Brücke. Geschobenes Holz schwimmt als Floß.
- Fehlermeldungen sind deutsch; bei Tippfehlern schlägt kubix das richtige Wort vor
  („Meintest du „gehe“?“).
