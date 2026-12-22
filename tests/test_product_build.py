"""Проверочная сборка. Работа с временными файлами, без сети и установки."""
import hashlib
from pathlib import Path
import zipfile

import pytest

from tools import check_local_build as build


def test_pyproject_names_every_module_and_data_source():
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib

    cfg = tomllib.loads((build.ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    cfg = cfg["tool"]["setuptools"]
    actual = {".".join(p.parent.relative_to(build.ROOT).parts)
              for p in (build.ROOT / "ecodoc").rglob("__init__.py")}
    assert actual | {"ecodoc._resources"} == set(cfg["packages"])
    assert not cfg["include-package-data"]
    assert cfg["package-dir"] == {"ecodoc._resources": "data"}
    assert "data-files" not in cfg
    data = cfg["package-data"]
    assert set(data["ecodoc._resources"]) == set(build.REFERENCE)
    resources = {name.replace(".", "/") + "/" + file
                 for name, names in data.items() if name != "ecodoc._resources" for file in names}
    assert resources == set(build.RESOURCES)


def test_stage_does_not_copy_user_files_or_tests(tmp_path):
    root, dest = tmp_path / "source", tmp_path / "stage"
    expected = (*build.RESOURCES, "ecodoc/__init__.py", *(f"data/{x}" for x in build.REFERENCE))
    for rel in (*expected, "README.md", "LICENSE", "pyproject.toml",
                ".env", "data/developer.json", "data/etalon_index.json",
                "ecodoc/data/customer.json", "tests/fixtures/context.json",
                "ecodoc/gui/ui.json", ".venv/private.py", "ecodoc/data/token.txt"):
        file = root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("test", encoding="utf-8")
    manifest = build.stage(root, dest)
    assert set(manifest) == {rel.replace("data/", "ecodoc/_resources/", 1)
                             if rel.startswith("data/") else rel for rel in expected}
    assert {f.relative_to(dest).as_posix() for f in dest.rglob("*") if f.is_file()} == {
        *expected, "README.md", "LICENSE", "pyproject.toml"}


@pytest.mark.parametrize("case", ["missing", "extra", "modified", "ok"])
def test_wheel_content_audit(tmp_path, case):
    path = tmp_path / "test.whl"
    item = "ecodoc/gui/source.html"
    expected = {item: hashlib.sha256(b"ok").hexdigest()}
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ecodoc-0.1.dist-info/METADATA", b"test")
        if case != "missing":
            archive.writestr(item, b"wrong" if case == "modified" else b"ok")
        if case == "extra":
            archive.writestr("tests/fixtures/context.json", b"test")
    if case == "ok":
        build.verify(path, expected)
    else:
        with pytest.raises(ValueError):
            build.verify(path, expected)


def test_build_keeps_secrets_and_working_paths_out(tmp_path, monkeypatch):
    for key in ("ECODOC_HOME", "ECODOC_WORKSPACE", "ECODOC_RESULTS", "OPENAI_API_KEY",
                "PYTHONPATH", "PIP_INDEX_URL", "OneDrive", "ECODOC_FKKO"):
        monkeypatch.setenv(key, "should-never-be-inherited")
    env = build.environment(tmp_path)
    assert "should-never-be-inherited" not in env.values()
    assert env["PIP_NO_INDEX"] == "1"
    for key in ("ECODOC_HOME", "ECODOC_WORKSPACE", "ECODOC_RESULTS", "USERPROFILE", "APPDATA"):
        path = Path(env[key])
        assert path.parent == tmp_path and path.is_dir()
