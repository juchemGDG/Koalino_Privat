"""kubix-Anbindung: Kommandozeilen-Protokoll, ohne dass kubix selbst installiert sein muss."""
import json
import sys

from koalino import kubix_aufgaben as ka


def test_auswerten_fehlendes_paket():
    stderr = "/usr/bin/python: No module named kubix"
    assert ka._auswerten(1, "", stderr) == (False, ka.FEHLT)
    assert ka._auswerten(1, "", "No module named 'kubix'") == (False, ka.FEHLT)


def test_auswerten_andere_fehler_und_unsinn():
    ok, text = ka._auswerten(1, "", "Traceback…\nKubixFehler: Aufgabe 9 gibt es nicht.\n")
    assert not ok and "Aufgabe 9" in text
    assert ka._auswerten(0, "kein json", "")[0] is False
    assert ka._auswerten(0, "", "")[0] is False


def test_auswerten_liest_letzte_zeile_trotz_banner():
    out = "Hello from the pygame community\n" + json.dumps([{"nr": 1, "titel": "A", "konzept": "B"}])
    ok, daten = ka._auswerten(0, out, "")
    assert ok and daten[0]["nr"] == 1


def test_aufruf_mit_stub_paket(tmp_path, monkeypatch):
    pkg = tmp_path / "libs" / "kubix"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "__main__.py").write_text(
        "import json, sys\n"
        "if sys.argv[1] == 'liste':\n"
        "    print(json.dumps([{'nr': 1, 'titel': 'Test', 'konzept': 'x'}]))\n"
        "else:\n"
        "    print(json.dumps({'py': sys.argv[3] + '/a.py', 'md': sys.argv[3] + '/a.md'}))\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "libs"))
    ok, liste = ka.lade_liste(sys.executable)
    assert ok and liste[0]["titel"] == "Test"
    ok, res = ka.exportiere(sys.executable, 1, "/x")
    assert ok and res["py"] == "/x/a.py"


def test_projektordner_darf_paket_nicht_verdecken():
    assert ka.ORDNERNAME != "kubix"


def test_installation_kommt_von_github_nicht_pypi():
    # kubix steht nicht auf PyPI; der bloße Name würde ein fremdes Paket installieren.
    assert ka.PIP_QUELLE.startswith("https://github.com/juchemGDG/kubix/")
    assert ka.PIP_QUELLE.endswith(".zip")
    from pathlib import Path
    quelle = (Path(ka.__file__).parent / "main_window.py").read_text(encoding="utf-8")
    assert '_run_pip(["kubix"]' not in quelle and "ka.PIP_QUELLE" in quelle
