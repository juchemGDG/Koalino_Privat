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
| `0x06` | LIST | Ordnerpfad (UTF-8, leer = `/`) | `FILES` oder `ERROR auth / not_found / busy / io / bad_frame` – nur mit Merkmal `files` |
| `0x07` | READ | JSON `{"path", "offset", "length"}` | `DATA` oder `ERROR auth / not_found / busy / io / bad_frame` – nur mit Merkmal `files` |
| `0x08` | WRITE | binär: offset, flags, Pfad, Bytes | `DONE` oder `ERROR auth / not_found / busy / io / full / denied / bad_frame / too_large` – nur mit Merkmal `files` |
| `0x09` | DELETE | Pfad (UTF-8) | `DONE` oder `ERROR auth / not_found / busy / io / denied / bad_frame` – nur mit Merkmal `files` |

RUN, STOP, LIST, READ, WRITE und DELETE erfordern eine vorherige Anmeldung per HELLO auf **derselben
Verbindung**. Nach einem Verbindungsabbruch muss die App sich neu anmelden.

## Board → App

| Typ | Name | Nutzdaten |
|---|---|---|
| `0x81` | INFO | JSON, siehe unten |
| `0x82` | OUTPUT | Konsolentext, UTF-8. Ein Frame zerschneidet nie ein Zeichen, kann aber mitten in einer Zeile enden. |
| `0x83` | STATUS | `{"running": bool, "reset": bool}` |
| `0x84` | ERROR | `{"code": "...", "message": "..."}`; `message` ist deutscher Anzeigetext |
| `0x85` | PONG | Nutzdaten des PING |
| `0x86` | FILES | JSON, siehe „Dateien auf dem Board“ |
| `0x87` | DATA | binär: offset (uint32 LE), size (uint32 LE), Bytes; siehe „Dateien auf dem Board“ |
| `0x88` | DONE | JSON `{"path": "...", "size": int}` nach WRITE bzw. DELETE |

**INFO:**

```json
{"proto": 1, "name": "NIT-ESP32-01", "platform": "esp32", "micropython": "1.24.1",
 "authorized": true, "running": false, "max_code": 32768, "features": ["files"]}
```

`features` (optional) zählt Erweiterungen auf, die das Board kann. Fehlt
das Feld, kann es keine. Bisher gibt es nur `files` (LIST, READ, WRITE, DELETE).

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

**Fehlercodes:** `auth`, `busy`, `too_large`, `bad_frame`, `encoding`,
mit Merkmal `files` zusätzlich `not_found`, `io`, `full` und `denied`. Unbekannte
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

## Dateien auf dem Board (Merkmal `files`)

Programme können Dateien ins Flash schreiben, z. B. Messwerte als
`messung.csv`. Mit LIST und READ holt die App sie aufs iPad, mit DELETE
löscht sie sie. Mit WRITE spielt die App Dateien auf, z. B. die
NIT-Bibliotheken nach `/lib`. Ein Board, das das kann, meldet in INFO
`"features": ["files"]`. Ältere Boards antworten auf die neuen Befehle mit
`ERROR bad_frame`; die App bietet die Funktionen dort gar nicht erst an.
`proto` bleibt 1.

**Pfade** sind UTF-8, mit `/` getrennt und beziehen sich auf die Wurzel
des Dateisystems (`messung.csv` = `/messung.csv`). Pfade mit `..` lehnt
das Board bei allen vier Befehlen mit `not_found` ab, auch bei WRITE. Ein
Pfad, der kein gültiges UTF-8 ist, ergibt `bad_frame`. Ein Frame über
`max_code` Bytes (bei WRITE nur mit viel zu großen Stücken möglich) ergibt
wie bei RUN `too_large`.

**LIST (`0x06`)**, Nutzdaten: Ordnerpfad, leer = `/`. Antwort FILES:

```json
{"path": "/", "free": 1048576, "entries": [
  {"name": "messung.csv", "size": 1834, "dir": false},
  {"name": "lib", "size": 0, "dir": true}]}
```

- `free` (optional): freier Platz im Dateisystem in Bytes (`os.statvfs`).

- `entries` enthält jede Datei und jeden Unterordner des Ordners, ohne `.`
  und `..`, in beliebiger Reihenfolge. `size` in Bytes (bei Ordnern 0).
- Passt die Liste nicht in ein Frame (sehr viele Dateien), kürzt das Board
  sie und setzt `"truncated": true`.
- Ein Pfad, der kein Ordner ist oder nicht existiert → `ERROR not_found`.

**READ (`0x07`)**, Nutzdaten:

```json
{"path": "/messung.csv", "offset": 0, "length": 4096}
```

Antwort DATA (binär, kein JSON):

```
+------------------+------------------+-----------------------------+
| offset           | size             | Bytes                       |
| uint32 LE        | uint32 LE        | 0 … length Bytes der Datei  |
+------------------+------------------+-----------------------------+
```

- `offset` wiederholt den angefragten Wert, `size` ist die aktuelle
  Dateigröße. Danach folgen die Bytes ab `offset`.
- Das Board darf weniger als `length` Bytes schicken (eigene Obergrenze,
  mindestens 512, empfohlen 4096), aber nie mehr. Ist `offset ≥ size`,
  kommen 0 Bytes.
- Die App fragt Stück für Stück, immer erst nach der Antwort das nächste
  Stück (`offset` += Anzahl Bytes). Sie hört auf, wenn `offset ≥ size` oder
  0 Bytes kamen. So braucht das Board nie mehr als ein Stück im RAM.
- Dateien werden als Bytes übertragen, nicht als Text: Ein Stück darf
  mitten in einem UTF-8-Zeichen enden.
- Fehlende Datei oder Ordner statt Datei → `ERROR not_found`; Lesefehler →
  `ERROR io`; kaputtes JSON → `ERROR bad_frame`.

**WRITE (`0x08`)**, Nutzdaten binär:

```
+-----------+--------+-------------+--------------+------------------+
| offset    | flags  | Pfadlänge   | Pfad         | Bytes            |
| uint32 LE | 1 Byte | 1 Byte (n)  | n Bytes UTF-8| Rest des Frames  |
+-----------+--------+-------------+--------------+------------------+
```

- `flags` Bit 0 = letztes Stück. Die übrigen Bits sind 0.
- `offset = 0`: Das Board legt fehlende Ordner des Pfads an und beginnt
  eine **neue** Datei `<Pfad>.part` (eine alte `.part` wird überschrieben).
- Jedes weitere Stück muss bei `offset` = bisher geschriebene Bytes
  beginnen, sonst `ERROR bad_frame`.
- Beim letzten Stück schließt das Board die Datei, löscht eine vorhandene
  Datei `<Pfad>` und benennt `<Pfad>.part` in `<Pfad>` um. Bricht die
  Übertragung ab, bleibt die alte Datei also unverändert; die `.part`-Datei
  darf liegen bleiben, bis sie überschrieben wird.
- Eine leere Datei ist ein einzelnes WRITE mit `offset = 0`, Bit 0 gesetzt
  und 0 Bytes.
- Antwort auf **jedes** Stück: DONE `{"path": "/lib/nit_bme280.py", "size": n}`,
  `size` = bisher geschriebene Bytes (nach dem letzten Stück: Dateigröße).
  Die App schickt das nächste Stück erst nach DONE.
- Die App schickt höchstens 4096 Bytes Dateiinhalt pro WRITE; das Board muss
  das annehmen.
- Flash voll → `ERROR full` (das Board löscht dann die `.part`-Datei);
  andere Schreibfehler → `ERROR io`.

**DELETE (`0x09`)**, Nutzdaten: Pfad. Löscht eine Datei oder einen leeren
Ordner. Antwort DONE `{"path": "...", "size": 0}`; fehlt die Datei →
`ERROR not_found`; Ordner nicht leer → `ERROR io`.

**Geschützte Dateien:** WRITE und DELETE auf Dateien, ohne die das Board
nicht mehr erreichbar wäre (z. B. `boot.py`, `ble_service.py`,
`ble_proto.py`, `ap_password.txt`), lehnt das Board mit `ERROR denied` ab.
Welche das sind, entscheidet die Firmware.

**Während ein Programm läuft** darf das Board LIST, READ, WRITE und DELETE
mit `ERROR busy` ablehnen. Die App bietet die Dateifunktionen nur an, wenn
kein Programm läuft. Das Board muss nach dem Programmende nichts schließen: Was das
Programm mit `close()` bzw. `with open(...)` geschrieben hat, liegt im
Flash.

```
App                                   Board
 │──── LIST "" ───────────────────────▶ │
 │ ◀──── FILES {"path":"/",entries…} ───│
 │──── READ {path, offset:0, …} ──────▶ │
 │ ◀──── DATA 0 | 6000 | 4096 Bytes ────│
 │──── READ {path, offset:4096, …} ───▶ │
 │ ◀──── DATA 4096 | 6000 | 1904 Bytes ─│  fertig
 │──── WRITE 0 | 0 | /lib/a.py | 4096 B▶ │
 │ ◀──── DONE {size: 4096} ─────────────│
 │──── WRITE 4096 | 1 | /lib/a.py | …  ▶ │  letztes Stück
 │ ◀──── DONE {size: 5210} ─────────────│  a.py.part → a.py
```

## Sicherheit

Das Passwort entspricht dem WLAN-Passwort des Boards (Deploy-Dialog,
`ap_password.txt`). Die Verbindung ist **nicht verschlüsselt**. Wer in
Funkreichweite mitschneidet, kann das Passwort lesen. Das entspricht dem
Schutzniveau der WLAN-Variante (Klassenpasswort, nur das Board und seine
Hardware gefährdet). Mit LIST/READ kann ein angemeldetes iPad alle Dateien
des Boards lesen, auch `ap_password.txt` – das Passwort kennt es ohnehin.
WRITE/DELETE auf die Firmware-Dateien sind gesperrt (`denied`), damit sich
niemand versehentlich aussperrt. Für Version 1 ist das ein bewusster Kompromiss: echtes
BLE-Pairing mit Passkey bräuchte eine Anzeige am Board und Bond-Speicher.

## Versionierung

`proto` in INFO wird bei inkompatiblen Änderungen erhöht. Neue Befehle oder
JSON-Felder sind kompatibel: Unbekannte Felder ignoriert die App, unbekannte
Befehle beantwortet das Board mit `ERROR bad_frame`.
