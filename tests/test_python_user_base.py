"""Pakete der mitgelieferten Runtime landen im Benutzerverzeichnis."""
from pathlib import Path

from koalino import config


def _fake_runtime(tmp_path: Path) -> Path:
    py = tmp_path / "python_runtime" / "python" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    py.write_text("")
    return py


def test_embedded_runtime_gets_user_base(tmp_path, monkeypatch):
    py = _fake_runtime(tmp_path)
    monkeypatch.setattr(config, "_embedded_runtime_candidates", lambda: [py])
    monkeypatch.setenv("PYTHONNOUSERSITE", "1")
    assert config.is_embedded_python(str(py))
    env = config.python_env(str(py))
    assert env["PYTHONUSERBASE"] == str(config.python_user_base())
    assert "PYTHONNOUSERSITE" not in env
    assert "python_runtime" not in env["PYTHONUSERBASE"]


def test_foreign_python_untouched(tmp_path, monkeypatch):
    py = _fake_runtime(tmp_path)
    monkeypatch.setattr(config, "_embedded_runtime_candidates", lambda: [py])
    monkeypatch.delenv("PYTHONUSERBASE", raising=False)
    other = tmp_path / "other" / "python3"
    other.parent.mkdir()
    other.write_text("")
    assert not config.is_embedded_python(str(other))
    assert "PYTHONUSERBASE" not in config.python_env(str(other))
    assert not config.is_embedded_python(None)
