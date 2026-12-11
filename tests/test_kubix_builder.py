"""kubix-Aufgaben-Builder: Datenmodell und Dialog (ohne dass kubix installiert sein muss)."""
import json
import os
import subprocess
import sys

import pytest

from koalino import kubix_aufgaben as ka
from koalino import kubix_builder as kb


def _beispiel():
    e = kb.Entwurf(8, 3)
    for y in range(3):
        e.setze_boden(4, y, "wasser")
    e.lege(2, 1, "holz")
    e.setze_boden(6, 1, "gold")
    e.setze_figur(0, 1)
    e.titel = "Über den Fluss"
    e.loesung = "figur.gehe()\nfor i in range(2):\n    figur.schiebe()\n    figur.gehe()\nfigur.gehe(3)"
    e.verlangt = ["schleife"]
    e.tipps = ["Holz schwimmt.", "  "]
    e.setze_ziel({"art": "steht_auf", "x": 6, "y": 1})
    return e


def test_stapeln_abbauen_und_hoehe():
    e = kb.Entwurf(3, 3, max_hoehe=3)
    assert e.lege(1, 1, "stein") and e.lege(1, 1, "holz")
    assert not e.lege(1, 1, "stein")                 # Boden + 2 Blöcke = max_hoehe
    assert e.spalten[1][1] == ["gras", "stein", "holz"] and e.bloecke(1, 1) == 2
    assert e.nimm(1, 1) and e.nimm(1, 1) and not e.nimm(1, 1)
    e.setze_boden(0, 0, "wasser")
    assert e.nimm(0, 0) and e.spalten[0][0] == ["gras"]   # Boden zurück zu Gras


def test_figur_drehen():
    e = kb.Entwurf()
    for erwartet in ("sueden", "westen", "norden", "osten"):
        e.drehe_figur()
        assert e.figur["richtung"] == erwartet


def test_groesse_aendern_behaelt_inhalt_und_raeumt_auf():
    e = _beispiel()
    e.setze_ziel({"art": "bloecke", "x": 2, "y": 1, "anzahl": 5})
    e.setze_figur(7, 2)
    e.groesse(5, 2, 2)
    assert e.spalten[2][1] == ["gras", "holz"] and e.spalten[4][0] == ["wasser"]
    assert (e.figur["x"], e.figur["y"]) == (4, 1)
    assert e.ziele == [{"art": "bloecke", "x": 2, "y": 1, "anzahl": 1}]   # (6|1) liegt außerhalb


def test_ziele_ersetzen_statt_doppeln():
    e = kb.Entwurf()
    e.setze_ziel({"art": "steht_auf", "x": 1, "y": 1})
    e.setze_ziel({"art": "steht_auf", "x": 2, "y": 2})
    e.setze_ziel({"art": "material", "x": 1, "y": 1, "material": "holz"})
    e.setze_ziel({"art": "material", "x": 1, "y": 1, "material": "stein"})
    e.setze_ziel({"art": "material", "x": 3, "y": 1, "material": "stein"})
    assert len(e.ziele) == 3 and e.ziele[0]["x"] == 2 and e.ziele[1]["material"] == "stein"
    e.entferne_ziele_auf(1, 1)
    assert [z["x"] for z in e.ziele] == [2, 3]


def test_maengel():
    e = kb.Entwurf()
    assert len(e.maengel()) == 2
    assert _beispiel().maengel() == []


def test_daten_hin_und_zurueck(tmp_path):
    e = _beispiel()
    d = e.als_daten()
    assert d["format"] == "kubix-aufgabe" and d["schluessel"] == "ueber_den_fluss"
    assert d["tipps"] == ["Holz schwimmt."] and d["loesung"].endswith("figur.gehe(3)\n")
    assert len(d["welt"]["spalten"]) == 8 and len(d["welt"]["spalten"][0]) == 3
    pfad = str(tmp_path / kb.dateiname_fuer(e.titel))
    e.speichere(pfad)
    assert pfad.endswith("ueber_den_fluss.kubix.json")
    e2 = kb.Entwurf.lade(pfad)
    assert e2.als_daten() == d


def test_vorschau_immer_ladbar():
    d = kb.Entwurf().vorschau_daten()
    assert d["titel"] and d["ziele"]


def test_fremde_datei_wird_abgelehnt():
    with pytest.raises(ValueError):
        kb.Entwurf.aus_daten({"format": "anders"})


def test_ziel_texte():
    for z in ({"art": "steht_auf", "x": 1, "y": 2}, {"art": "material", "x": 1, "y": 2, "material": "holz"},
              {"art": "bloecke", "x": 1, "y": 2, "anzahl": 3}, {"art": "sagt", "text": "7"},
              {"art": "blickrichtung", "richtung": "norden", "meldung": "Dreh dich!"}):
        assert not kb.ziel_text(z).startswith("?")


def test_schluessel_wie_in_kubix():
    assert kb.schluessel_aus("Über den Fluß!") == "ueber_den_fluss"


def _hat_kubix_mit_dateien():
    r = subprocess.run([sys.executable, "-c", "import kubix.datei"], capture_output=True)
    return r.returncode == 0


@pytest.mark.skipif(not _hat_kubix_mit_dateien(), reason="kubix mit Aufgabendateien nicht installiert")
def test_kubix_akzeptiert_und_loest_builder_datei(tmp_path):
    pfad = str(tmp_path / "fluss.kubix.json")
    _beispiel().speichere(pfad)
    ok, res = ka.teste_datei(sys.executable, pfad)
    assert ok and res == {"ok": True, "probleme": []}, res
    ok, res = ka.exportiere_datei(sys.executable, pfad, str(tmp_path / "klasse"))
    assert ok and res["py"].endswith("Aufgabe_ueber_den_fluss.py")


def test_auswerten_fehler_und_zu_alt():
    assert ka._auswerten(1, json.dumps({"fehler": "Ziel 1: kaputt"}), "") == (False, "Ziel 1: kaputt")
    alt_hilfe = "python -m kubix liste | export <nr> <ordner> [--loesung]\n"
    assert ka._auswerten(2, "", alt_hilfe) == (False, ka.ZU_ALT)


# ---------------------------------------------------------------------------
# Dialog (offscreen)

@pytest.fixture
def app():
    QtWidgets = pytest.importorskip("PyQt6.QtWidgets")   # CI-Tests laufen ohne PyQt6
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_dialog_bauen_und_speichern(app, tmp_path, monkeypatch):
    # kubix-Aufrufe im Hintergrund durch Platzhalter ersetzen
    monkeypatch.setattr(ka, "bild_datei", lambda py, js, png: (False, ka.FEHLT))
    dlg = kb.KubixBuilderDialog(sys.executable, str(tmp_path))
    r = dlg._raster
    r.werkzeug = "ziegel"
    r.anwenden("ziegel", 2, 2)
    r.anwenden("ziegel", 2, 2, ziehen=True)
    assert dlg._e.bloecke(2, 2) == 2 and dlg._geaendert
    r.anwenden("stein", 2, 2, rechts=True)
    assert dlg._e.bloecke(2, 2) == 1
    dlg._rueckgaengig()
    assert dlg._e.bloecke(2, 2) == 2                  # Rückgängig macht das Abbauen ungeschehen
    r.anwenden(kb.KUBI, 3, 1)
    assert (dlg._e.figur["x"], dlg._e.figur["y"]) == (3, 1)
    dlg._titel.setText("Türme")
    assert dlg._e.titel == "Türme"
    dlg._e.setze_ziel({"art": "bloecke", "x": 2, "y": 2, "anzahl": 3})
    dlg._welt_geaendert()
    assert dlg._ziele.count() == 1
    dlg._breite.setValue(3)                           # Ziel auf (2|2) bleibt drin
    assert dlg._e.breite == 3 and len(dlg._e.ziele) == 1
    pfad = str(tmp_path / "tuerme.kubix.json")
    assert dlg._schreiben(pfad) and not dlg._geaendert
    assert json.load(open(pfad, encoding="utf-8"))["ziele"][0]["anzahl"] == 3
    dlg2 = kb.KubixBuilderDialog(sys.executable, str(tmp_path))
    assert dlg2.oeffne(pfad) and dlg2._titel.text() == "Türme" and dlg2._breite.value() == 3
    for d in (dlg, dlg2):
        d._geaendert = False
        d.close()
    assert not os.path.exists(dlg._tmp)


def test_ziel_dialog(app):
    e = kb.Entwurf()
    dlg = kb.ZielDialog(e, {"art": "material", "x": 3, "y": 2, "material": "gold", "meldung": "Gold!"})
    assert dlg.ziel() == {"art": "material", "x": 3, "y": 2, "material": "gold", "meldung": "Gold!"}
    dlg._art.setCurrentIndex(list(kb.ZIELARTEN).index("sagt"))
    dlg._text.setText("7")
    dlg._meldung.setText("")
    assert dlg.ziel() == {"art": "sagt", "text": "7"}
