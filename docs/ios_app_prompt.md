# Prompt: Koalino-iPad-App (Xcode-Projekt „Koalino_IPAD“)

> **Vorbereitung (einmalig, von Hand):**
> 1. In Xcode ein neues Projekt anlegen: *iOS → App*, Name `Koalino_IPAD`,
>    Interface SwiftUI, Sprache Swift, Testing System *Swift Testing*, kein
>    Core Data.
> 2. Im Projektordner einen Ordner `Spec/` anlegen und dorthin kopieren:
>    - `docs/ble_protokoll.md` (Protokoll),
>    - `docs/ble_testvektoren.json` (Testvektoren),
>    - `firmware/ble_proto.py` (Referenzimplementierung des Protokolls),
>    - `firmware/tools/ble_testclient.py` (Referenz-Client in Python; braucht
>      `ble_proto.py` im selben Ordner).
> 3. Alles ab der Linie unten als ersten Prompt an Claude geben.

---

Du baust eine iPad-App, mit der Schülerinnen und Schüler (ca. 10–16 Jahre)
MicroPython-Programme für ein Mikrocontroller-Board schreiben, per
**Bluetooth LE** auf das Board schicken, starten und stoppen und die
Konsolenausgabe live sehen. Die App gehört zum Projekt **Koalino**, einer
Lernumgebung für den Informatikunterricht. Die Boards (ESP32-C3,
Raspberry Pi Pico W) laufen mit einer fertigen MicroPython-Firmware, die den
BLE-Dienst bereitstellt. Die Board-Seite ist **fertig und nicht Teil dieser
Aufgabe**.

Warum Bluetooth: Schul-iPads werden per MDM verwaltet. Oft dürfen sie kein
fremdes WLAN wählen, und wenn doch, verlieren sie im Board-WLAN das Internet.
Per BLE bleibt das iPad im Schul-WLAN.

## Verbindliche Grundlagen

- **Lies zuerst `Spec/ble_protokoll.md` vollständig.** Es ist die einzige
  Quelle für UUIDs, Frame-Format, Befehle, Antworten und Abläufe. Weiche nicht
  davon ab. Wenn etwas unklar ist, frag nach, statt zu raten.
- `Spec/ble_testvektoren.json` ist der Vertrag mit der Board-Firmware. Die
  Protokollschicht muss alle Vektoren in Unit-Tests bestehen (Bundle-Ressource
  des Test-Targets). Diese Datei nie ändern.
- `Spec/ble_proto.py` ist die Python-Referenz der Protokollschicht (läuft so
  auf dem Board): Frame-Kodierung, `FrameReader` mit Überlesen zu großer
  Frames, UTF-8-sichere Stückelung. Die Swift-Schicht soll sich genauso
  verhalten.
- `Spec/ble_testclient.py` zeigt einen funktionierenden Client (Python/bleak):
  Sitzungsablauf, Stückelung, Stopp. Nutze ihn als Referenz für die Logik.
- iPadOS 17 als Mindestversion. Nur iPad (keine iPhone-Optimierung nötig,
  aber auch nicht aktiv verhindern). SwiftUI, `@Observable`, CoreBluetooth.
  **Keine Drittanbieter-Pakete**, keine Netzwerkzugriffe, kein Tracking.
- Die Oberfläche ist komplett **deutsch**. Fehlermeldungen sind kindgerecht
  und konkret („Board nicht gefunden – ist es eingeschaltet und in der
  Nähe?“). `message` aus `ERROR`-Frames wird direkt angezeigt.
- Swift-Concurrency: Den `CBCentralManager` mit `queue: .main` anlegen und
  die Verbindungsklasse `@MainActor` machen. Die Delegate-Methoden
  `nonisolated` deklarieren und darin `MainActor.assumeIsolated { … }`
  verwenden. Keine eigenen Threads. Falls Strict Concurrency (Swift 6) mit
  CoreBluetooth hakt, für das Target Swift-5-Modus mit „complete“-Prüfung
  wählen und das kurz begründen.

## Architektur

Drei Schichten, damit fast alles ohne Hardware testbar ist:

1. **`BoardProtocol`** (reine Swift-Logik, keine Imports außer Foundation):
   - `Frame` (Typ, Nutzdaten), `encode(_:) -> Data`,
   - `FrameReader` (Strom rein, Frames raus, Überlesen zu großer Frames wie
     im Protokoll),
   - Typen für INFO/STATUS/ERROR (`Codable`, unbekannte Felder ignorieren),
   - `splitStream(_:chunk:)`.
   Tests gegen alle Testvektoren und zusätzlich zufällige Stückelungen.
2. **`BoardTransport`** (Protokoll, also Swift-`protocol`) mit zwei Implementierungen:
   - `BluetoothTransport`: Scannen nach der Dienst-UUID. Ergebnisse mit
     Name (`CBAdvertisementDataLocalNameKey`) und RSSI, stärkstes Signal
     zuerst, laufend aktualisiert. Verbinden, Dienste und Charakteristiken
     entdecken, Notify auf TX einschalten. Schreiben auf RX
     **`.withResponse`** in Stücken von
     `maximumWriteValueLength(for: .withResponse)`, dabei die nächste
     Teilmenge erst nach `didWriteValueFor` senden (eigene Warteschlange).
     Trennungen erkennen.
   - `SimulatedBoard`: ein Board im Speicher, das das Protokoll spricht.
     Passwort `mint2026`. RUN „führt“ den Code aus, indem es für jede
     `print(...)`-Zeile den Inhalt (vereinfacht) im Sekundentakt ausgibt und
     am Ende STATUS schickt. STOP beendet. Dazu INFO, PING und Fehlerfälle
     (busy, auth). Gedacht für SwiftUI-Previews, UI-Tests und die
     Entwicklung ohne Board. In der App über einen versteckten
     Entwicklerschalter erreichbar (z. B. 5× auf das Logo tippen), nicht in
     der normalen Board-Liste.
3. **`BoardSession`** (`@Observable`, `@MainActor`): Zustandsautomat über
   einem Transport: getrennt → verbinde → frage INFO ab (bei `proto` ≠ 1:
   Hinweis „Bitte das Board mit Koalino neu bespielen“) → HELLO → bereit.
   Weitere Zustände: läuft / stoppe. Veröffentlicht Konsolentext,
   `isRunning`, Board-Name und letzten Fehler. **Automatisches
   Wiederverbinden**, wenn die Verbindung abbricht (z. B. Board-Neustart nach
   `reset: true`): einige Sekunden lang erneut verbinden, dann aufgeben und
   melden. Timeouts für jede Antwort, z. B. 5 s, bei STOP 6 s.

## Funktionen (Version 1)

**Board wählen**
- Liste der Boards in der Nähe (Name, Signalbalken), „Verbinden“.
- Das Passwort wird pro Board-Namen im **Schlüsselbund** gespeichert und
  beim nächsten Mal automatisch genutzt. Ist es falsch, erneut fragen.
  Vorbelegung `mint2026`.
- Das zuletzt genutzte Board steht oben und ist markiert.
- Bluetooth-Zustände abfangen: aus („Bitte Bluetooth einschalten“), nicht
  erlaubt („In den Einstellungen erlauben“ mit Link), per MDM gesperrt bzw.
  `.unsupported` (verständlicher Hinweis an die Lehrkraft).

**Editor**
- Monospace-Schrift, Zeilennummern wünschenswert. Umsetzung als
  `UITextView` über `UIViewRepresentable`, denn `TextEditor` reicht nicht.
- **Unbedingt aus:** Autokorrektur, automatische Großschreibung,
  Rechtschreibprüfung, Smart Quotes, Smart Dashes, Smart Insert/Delete.
  Sonst wird Python-Code kaputt (typografische Anführungszeichen).
- Zusatztastenleiste über der Bildschirmtastatur (`inputAccessoryView`):
  `Tab ( ) [ ] { } : " ' _ = # < > +`. Tab rückt 4 Leerzeichen ein.
- Automatisches Einrücken: Nach Enter wird die Einrückung der vorigen Zeile
  übernommen, nach einer Zeile, die auf `:` endet, kommen 4 Leerzeichen dazu.
- Hardware-Tastatur: `⌘↩` = Ausführen, `⌘.` = Stopp.
- Syntax-Hervorhebung für Python (Schlüsselwörter, Strings, Kommentare,
  Zahlen, Funktionsnamen), hell und dunkel. Darf ein späterer Meilenstein
  sein, die Architektur aber gleich darauf auslegen.

**Ausführen und Konsole**
- Großer „▶ Ausführen“-Knopf (sendet RUN mit dem Editorinhalt) und
  „■ Stopp“. Beide sind nur aktiv, wenn es zum Zustand passt.
- Die Konsole liegt neben dem Editor (quer) bzw. darunter (hochkant):
  Monospace, scrollt automatisch nach unten, solange man nicht selbst
  hochgescrollt hat. „Leeren“-Knopf. Höchstens 2000 Zeilen behalten.
- OUTPUT-Frames können mitten in einer Zeile enden, also einfach anhängen.
  Python-Tracebacks bei Fehlern rot einfärben (Zeilen ab `Traceback`).
- Vor dem Senden prüfen, ob der Code in UTF-8 größer als `max_code` aus
  INFO ist. Dann eine Meldung zeigen statt zu senden.

**Projekte**
- Programme als `.py`-Dateien im Dokumente-Ordner der App ablegen und in der
  Dateien-App sichtbar machen (`UIFileSupportsInPlaceEditing` /
  `LSSupportsOpeningDocumentsInPlace`, `UIFileSharingEnabled`).
- Liste: neu, umbenennen, duplizieren, löschen, teilen (Share Sheet),
  `.py` importieren.
- Automatisch speichern (nach kurzer Tipp-Pause und beim Wechsel in den
  Hintergrund). Ein Verlust von Schülerarbeit ist der schlimmste Fehler,
  den die App machen kann.
- Beispiele als Vorlagen. Genau diese vier, Inhalt wörtlich übernehmen:

```python
# Hallo Welt
import time

zaehler = 0
while True:
    print("Hallo Welt", zaehler)
    zaehler += 1
    time.sleep(1)
```

```python
# LED blinken
from machine import Pin
import time

# Pin 8 = eingebaute LED vieler ESP32-C3-Boards (ggf. anpassen)
led = Pin(8, Pin.OUT)

while True:
    led.on()
    time.sleep(0.5)
    led.off()
    time.sleep(0.5)
```

```python
# Taster lesen
from machine import Pin
import time

taster = Pin(9, Pin.IN, Pin.PULL_UP)

while True:
    if taster.value() == 0:
        print("Taster gedrückt")
    time.sleep_ms(100)
```

```python
# Analogwert messen
from machine import Pin, ADC
import time

adc = ADC(Pin(2))
adc.atten(ADC.ATTN_11DB)   # Messbereich bis ca. 3,3 V

while True:
    print(adc.read_u16())
    time.sleep_ms(200)
```

## Plattform und App Store

- `Info.plist`: `NSBluetoothAlwaysUsageDescription` = „Koalino verbindet
  sich per Bluetooth mit deinem Mikrocontroller-Board, um deine Programme
  darauf auszuführen.“ Kein Background-Modus (nur Vordergrund).
- `PrivacyInfo.xcprivacy` anlegen: keine Datenerhebung, kein Tracking. Nur
  die tatsächlich genutzten „Required Reason APIs“ deklarieren (z. B.
  UserDefaults).
- Die App muss **auch ohne Board sinnvoll sein** (Editor, Projekte,
  Beispiele). Das ist wichtig für die App-Store-Prüfung (Richtlinie 4.2) und
  für den Unterricht.
- Für die Prüfung in `Spec/APP_REVIEW.md` einen Text vorbereiten: Die App
  steuert eigene Hardware, ein Demo-Video wird beigelegt, und der Simulator
  ist über den Entwicklerschalter erreichbar.
- App-Icon-Platzhalter genügt.

## Vorgehen in Meilensteinen

Arbeite die Meilensteine nacheinander ab. Nach jedem: bauen, alle Tests
grün, kurz berichten, was fertig ist und was offen bleibt. Dann auf mein OK
warten.

1. **Protokollschicht** und Tests gegen `ble_testvektoren.json`. Noch keine
   UI.
2. **`SimulatedBoard` + `BoardSession`** mit Tests: Anmelden, falsches
   Passwort, Ausführen, Ausgabe, Stopp, busy, Wiederverbinden nach Abbruch.
3. **UI mit Simulator**: Board-Liste, Editor (ohne Hervorhebung), Konsole,
   Ausführen/Stopp, Projekte, Beispiele. In der App ist alles mit dem
   simulierten Board benutzbar.
4. **`BluetoothTransport`**. Auf echter Hardware teste ich selbst. Schreib
   mir dazu eine kurze Checkliste: welche Fälle, was erwartet wird.
5. **Feinschliff**: Syntax-Hervorhebung, Tastaturkürzel, Bluetooth-Zustände,
   Barrierefreiheit (Dynamic Type in Listen, VoiceOver-Labels für die
   Knöpfe), `PrivacyInfo.xcprivacy`, `APP_REVIEW.md`.

## Nicht tun

- Keine WebView und keine Einbettung der Weboberfläche des Boards.
- Keine eigenen Erweiterungen des Protokolls. Wenn etwas fehlt, schlag es
  mir vor; die Firmware passe ich dann in Koalino an.
- Keine Analytics, kein Crash-Reporting-SDK, keine Konten, kein Login.
