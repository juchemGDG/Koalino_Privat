"""Tests für die Syntaxprüfung beim Tippen (koalino/live_check.py)."""
from koalino.live_check import check, explain


def _marked(src: str) -> str:
    i = check(src)
    return src.split("\n")[i.line - 1][i.col:i.end_col]


def test_gueltiger_code_ohne_meldung():
    assert check("") is None
    assert check("import machine\n@micropython.native\ndef f():\n    return const(3)\n") is None


def test_syntaxwarnung_ist_kein_fehler():
    assert check("s = '\\d'\n") is None


def test_fehlender_doppelpunkt():
    i = check("x = 3\nif x > 2\n    print(x)\n")
    assert i.line == 2
    assert "Doppelpunkt" in i.text_de


def test_spalten_mit_umlauten():
    # Spalten sind Zeichen, keine Bytes – das letzte Wort vor dem fehlenden ":".
    assert _marked("größe = 5\nif größe > 3\n    pass\n") == "3"


def test_offene_klammer_markiert_die_klammer():
    i = check("print('hallo'\nx = 1\n")
    assert (i.line, _marked("print('hallo'\nx = 1\n")) == (1, "(")
    assert "nie geschlossen" in i.text_de


def test_einrueckung_markiert_ganze_zeile():
    src = "for i in range(3):\nprint(i)\n"
    i = check(src)
    assert i.etype == "IndentationError"
    assert _marked(src) == "print(i)"
    assert "„for“ in Zeile 1" in i.text_de


def test_vergleich_mit_einfachem_gleich():
    assert "==" in check("if x = 3:\n    pass\n").text_de


def test_typografische_anfuehrungszeichen():
    assert "Anführungszeichen" in check("print(„hallo“)\n").text_de


def test_unbekannte_meldung_hat_trotzdem_text():
    assert explain("SyntaxError", "etwas völlig Neues")


def test_doppelpunkt_statt_semikolon():
    src = ("for _ in range(5):\n"
           "    led.on(): time.sleep(0.3)\n"
           "    led.off(): time.sleep(0.3)\n")
    issue = check(src)
    assert issue.line == 2
    assert src.split("\n")[1][issue.col:issue.end_col] == ":"
    assert "Semikolon" in issue.text_de


def test_doppelpunkt_statt_semikolon_nach_if():
    issue = check("if x:\n    a = 1: b = 2\n")
    assert "Semikolon" in issue.text_de
    issue = check("if x: a(): b()\n")
    assert issue.col == 9 and "Semikolon" in issue.text_de


def test_echte_doppelpunkte_kein_semikolon_hinweis():
    for src in ("if x == 1 print(2):\n", "d = {1: 2\n", "def f(:\n    pass\n"):
        issue = check(src)
        assert issue is not None and "Semikolon" not in issue.text_de, src
