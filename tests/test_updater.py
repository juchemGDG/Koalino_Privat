import subprocess
import sys

import pytest

from koalino import updater


def test_parse_version():
    assert updater.parse_version("v1.15.11") == (1, 15, 11)
    assert updater.parse_version("1.16.0-beta.1") == (1, 16, 0)
    assert updater.parse_version("") == ()


@pytest.mark.parametrize("remote,local,expected", [
    ("1.16.0", "1.15.11", True),
    ("v1.15.11", "1.15.11", False),
    ("1.15.10", "1.15.11", False),
    ("1.16", "1.16.0", False),
    ("2.0.0", "1.99.99", True),
    ("kaputt", "1.0.0", False),
])
def test_is_newer(remote, local, expected):
    assert updater.is_newer(remote, local) is expected


def test_asset_for():
    assert updater.asset_for(updater.WIN_SETUP) == "Koalino-Setup.exe"
    assert updater.asset_for(updater.MACOS_APP) == "Koalino-macos-app.zip"
    assert updater.asset_for(updater.LINUX_DIR, "aarch64") == "Koalino-linux-aarch64.tar.gz"
    assert updater.asset_for(updater.WIN_PORTABLE) is None
    assert updater.asset_for(updater.SOURCE) is None


def test_source_install_kind():
    # Tests laufen nie aus einem PyInstaller-Bundle.
    assert updater.install_kind() == updater.SOURCE


def test_managed_marker(tmp_path):
    assert updater.is_managed(tmp_path) is False
    (tmp_path / updater.MANAGED_MARKER).write_text("x")
    assert updater.is_managed(tmp_path) is True
    assert updater.asset_for(updater.MANAGED) is None


def test_managed_ignored_from_source():
    # Aus dem Quellcode gestartet gibt es keinen Programmordner mit Markierung.
    assert updater.is_managed() is False


def test_windows_script_mentions_paths():
    s = updater.windows_setup_script(42, r"C:\Temp\x\Koalino-Setup.exe", r"C:\Users\Jörg\Koalino")
    assert '"PID eq 42"' in s
    assert r'/DIR="C:\Users\Jörg\Koalino"' in s
    assert r'start "" "C:\Users\Jörg\Koalino\Koalino.exe"' in s
    assert "/SILENT" in s


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX-Skript")
def test_posix_swap_replaces_folder(tmp_path):
    cur = tmp_path / "Ko'alino"
    cur.mkdir()
    (cur / "alt.txt").write_text("alt")
    staging = tmp_path / ".stage"
    new = staging / "Koalino"
    new.mkdir(parents=True)
    (new / "neu.txt").write_text("neu")
    marker = tmp_path / "gestartet"
    # PID eines bereits beendeten Prozesses: Skript wartet nicht.
    p = subprocess.Popen(["true"])
    p.wait()
    script = tmp_path / "s.sh"
    script.write_text(updater.posix_swap_script(
        p.pid, str(cur), str(new), ["touch", str(marker)]))
    subprocess.run(["/bin/sh", str(script)], check=True, timeout=30)
    for _ in range(50):
        if marker.exists():
            break
        subprocess.run(["sleep", "0.1"])
    assert (cur / "neu.txt").exists()
    assert not (cur / "alt.txt").exists()
    assert not (tmp_path / "Ko'alino.alt").exists()
    assert not staging.exists()
    assert marker.exists()
    assert not script.exists()


def test_unpack_linux(tmp_path, monkeypatch):
    import tarfile
    src = tmp_path / "build" / "Koalino"
    src.mkdir(parents=True)
    (src / "Koalino").write_text("#!/bin/sh\n")
    archive = tmp_path / "pkg.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        tf.add(src, arcname="Koalino")
    installed = tmp_path / "apps" / "Koalino"
    installed.mkdir(parents=True)
    monkeypatch.setattr(updater, "app_location", lambda: installed)
    new_dir = updater.unpack_linux(archive)
    assert new_dir.parent.parent == installed.parent
    assert (new_dir / "Koalino").is_file()


def test_unpack_linux_rejects_foreign_archive(tmp_path, monkeypatch):
    import tarfile
    (tmp_path / "x.txt").write_text("x")
    archive = tmp_path / "pkg.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        tf.add(tmp_path / "x.txt", arcname="x.txt")
    installed = tmp_path / "apps" / "Koalino"
    installed.mkdir(parents=True)
    monkeypatch.setattr(updater, "app_location", lambda: installed)
    with pytest.raises(OSError):
        updater.unpack_linux(archive)
    assert [p.name for p in installed.parent.iterdir()] == ["Koalino"]
