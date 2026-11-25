# Koalino-Board ↔ iPad-App: Bluetooth-LE-Protokoll (Version 1)

Referenzimplementierung: [`firmware/ble_proto.py`](../firmware/ble_proto.py)
(Board: [`firmware/ble_service.py`](../firmware/ble_service.py), Desktop-Client:
[`firmware/tools/ble_testclient.py`](../firmware/tools/ble_testclient.py)).
Testvektoren für beide Seiten: [`docs/ble_testvektoren.json`](ble_testvektoren.json).

## Ziel

Die iPad-App schickt MicroPython-Code an ein Board, startet und stoppt ihn
und zeigt die Konsolenausgabe live an. Das iPad bleibt dabei im Schul-WLAN.
Funktional entspricht das der Weboberfläche des Boards (`/api/run`,
`/api/stop`, `/api/output`).

## GATT

| | UUID | Eigenschaften |
|---|---|---|
| Dienst | `4b4f414c-494e-4f00-8d3a-5e1f6c2a9b01` | primär |
| RX (App → Board) | `4b4f414c-494e-4f01-8d3a-5e1f6c2a9b01` | Write, Write Without Response |
| TX (Board → App) | `4b4f414c-494e-4f02-8d3a-5e1f6c2a9b01` | Read, Notify |

**Werbung (Advertising):** Die Werbedaten enthalten die Dienst-UUID, die
Scan-Antwort den Namen (`NIT-ESP32-01`, `NIT-PICO-07`, …; gleich der
WLAN-SSID). Die App sucht mit
`scanForPeripherals(withServices: [Dienst-UUID])`. Den Namen liest sie aus
`CBAdvertisementDataLocalNameKey`, nicht aus `peripheral.name`, denn iOS
cached Letzteres.

**Eine Verbindung pro Board.** Solange ein iPad verbunden ist, wirbt das
Board nicht und verschwindet aus den Scan-Listen anderer iPads.

## Rahmen (Frames)

Beide Richtungen sind ein **Byte-Strom**. Er besteht aus Frames:

```
+--------+----------------------+------------------+
| Typ    | Länge (uint16, LE)   | Nutzdaten        |
| 1 Byte | 2 Bytes              | Länge Bytes      |
+--------+----------------------+------------------+
```

- Der Sender zerlegt den Strom beliebig in Writes bzw. Notifications. Jedes
  Stück ist höchstens so groß wie die ausgehandelte Nutzlast
  (iOS: `maximumWriteValueLength(for: .withResponse)`, Board: ATT-MTU − 3).
- Der Empfänger hängt alles an einen Puffer und schneidet vollständige
  Frames heraus. Ein Frame kann über viele Notifications verteilt sein, und
  eine Notification kann mehrere Frames enthalten.
- **App → Board immer mit `.withResponse` schreiben.** CoreBluetooth hält
  damit die Reihenfolge und bremst automatisch. Writes ohne Antwort gehen
  ebenfalls, dann aber nur mit `canSendWriteWithoutResponse`.
- Texte sind UTF-8, JSON-Nutzdaten sind UTF-8-JSON-Objekte.

## App → Board

| Typ | Name | Nutzdaten | Antwort |
|---|---|---|---|
| `0x01` | HELLO | Passwort (UTF-8) | `INFO` mit `authorized: true` oder `ERROR auth` (nach ca. 0,5 s) |
| `0x02` | RUN | Programmcode (UTF-8, ≤ `max_code` Bytes) | `STATUS {running: true}` oder `ERROR busy / too_large / encoding / auth` |
| `0x03` | STOP | – | `STATUS {running: false, reset: bool}` (kann bis ca. 3 s dauern) |
| `0x04` | INFO | – | `INFO` (auch ohne Anmeldung) |
| `0x05` | PING | beliebig | `PONG` mit denselben Bytes |

RUN und STOP erfordern eine vorherige Anmeldung per HELLO auf **derselben
Verbindung**. Nach einem Verbindungsabbruch muss die App sich neu anmelden.

## Board → App

| Typ | Name | Nutzdaten |
|---|---|---|
| `0x81` | INFO | JSON, siehe unten |
| `0x82` | OUTPUT | Konsolentext, UTF-8. Ein Frame zerschneidet nie ein Zeichen, kann aber mitten in einer Zeile enden. |
| `0x83` | STATUS | `{"running": bool, "reset": bool}` |
| `0x84` | ERROR | `{"code": "...", "message": "..."}`; `message` ist deutscher Anzeigetext |
| `0x85` | PONG | Nutzdaten des PING |

**INFO:**

```json
{"proto": 1, "name": "NIT-ESP32-01", "platform": "esp32", "micropython": "1.24.1",
 "authorized": true, "running": false, "max_code": 32768}
```

**STATUS kommt unaufgefordert**, wenn ein Programm von selbst endet
(`running: false`). Das passiert erst, nachdem seine gesamte Ausgabe
verschickt wurde. `reset: true` nach STOP heißt: Das Programm reagierte
nicht (Endlosschleife ohne `sleep`/`print`), und das Board startet in
ca. 0,3 s neu. Die Verbindung bricht ab, die App verbindet sich nach ein
paar Sekunden neu.

**Ausgabe nach dem Anmelden:** Direkt nach HELLO schickt das Board die
vorhandene Ausgabe des laufenden oder zuletzt gelaufenen Programms (Puffer
mit bis zu 800 Zeilen). Nach einem Verbindungsabbruch sieht die App so,
was inzwischen passiert ist. Die App sollte ihre Konsole deshalb beim
Anmelden leeren.

**Fehlercodes:** `auth`, `busy`, `too_large`, `bad_frame`, `encoding`. Unbekannte
Codes behandelt die App wie einen allgemeinen Fehler und zeigt `message` an.

## Ablauf

```
App                                   Board
 │  verbinden, TX-Notify einschalten    │
 │──── INFO ──────────────────────────▶ │
 │ ◀────────────────────────── INFO ────│  proto prüfen (≠ 1 → "Board aktualisieren")
 │──── HELLO "mint2026" ──────────────▶ │
 │ ◀──────── INFO {authorized:true} ────│
 │ ◀──────── OUTPUT … (alter Puffer) ───│
 │──── RUN "<code>" ──────────────────▶ │
 │ ◀──────── STATUS {running:true} ─────│
 │ ◀──────── OUTPUT "Hallo Welt 0\n" ───│  …
 │──── STOP ──────────────────────────▶ │
 │ ◀──────── STATUS {running:false} ────│
```

## Sicherheit

Das Passwort entspricht dem WLAN-Passwort des Boards (Deploy-Dialog,
`ap_password.txt`). Die Verbindung ist **nicht verschlüsselt**. Wer in
Funkreichweite mitschneidet, kann das Passwort lesen. Das entspricht dem
Schutzniveau der WLAN-Variante (Klassenpasswort, nur das Board und seine
Hardware gefährdet). Für Version 1 ist das ein bewusster Kompromiss: echtes
BLE-Pairing mit Passkey bräuchte eine Anzeige am Board und Bond-Speicher.

## Versionierung

`proto` in INFO wird bei inkompatiblen Änderungen erhöht. Neue Befehle oder
JSON-Felder sind kompatibel: Unbekannte Felder ignoriert die App, unbekannte
Befehle beantwortet das Board mit `ERROR bad_frame`.
