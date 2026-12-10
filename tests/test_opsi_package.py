"""Vorlage für das opsi-Paket (release/opsi) passt zu Installer und Updater."""
import re
import tomllib
from pathlib import Path

from koalino import updater

ROOT = Path(__file__).resolve().parents[1]
OPSI = ROOT / "release" / "opsi"
ISS = (ROOT / "release" / "installer.iss").read_text(encoding="utf-8")


def _control() -> dict:
    text = (OPSI / "OPSI" / "control.toml").read_text(encoding="utf-8")
    text = text.replace("@PRODUCT_VERSION@", "1.2.3").replace("@PACKAGE_VERSION@", "1")
    return tomllib.loads(text)


def test_control_toml():
    ctl = _control()
    product = ctl["Product"]
    assert product["id"] == "koalino"
    assert product["type"] == "LocalbootProduct"
    for key in ("setupScript", "uninstallScript"):
        assert (OPSI / "CLIENT_DATA" / product[key]).is_file()
    props = {p["name"] for p in ctl["ProductProperty"]}
    assert props == {"desktop-icon", "associate-py"}


def test_tasks_exist_in_installer():
    tasks = set(re.findall(r'^Name: "(\w+)"; Description', ISS, re.M))
    assert {"desktopicon", "associatepy"} <= tasks


def test_uninstall_uses_installer_appid():
    app_id = re.search(r"^AppId=\{(\{[0-9A-F-]+\})", ISS, re.M).group(1)
    script = (OPSI / "CLIENT_DATA" / "uninstall.opsiscript").read_text(encoding="utf-8")
    assert f"Uninstall\\{app_id}_is1" in script


def test_installer_supports_allusers_and_marker():
    assert "PrivilegesRequiredOverridesAllowed=commandline" in ISS
    assert "DefaultDirName={autopf}" in ISS
    assert f"{{app}}\\{updater.MANAGED_MARKER}" in ISS
    setup = (OPSI / "CLIENT_DATA" / "setup.opsiscript").read_text(encoding="utf-8")
    assert "/ALLUSERS" in setup and "Koalino-Setup.exe" in setup
