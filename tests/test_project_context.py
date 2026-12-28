import pytest

import config
from project_context import load_project_context


def test_context_has_description_and_real_files(tmp_path):
    (tmp_path / "PROJECT.md").write_text("Uses React", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "dog.ts").write_text("class Dog", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "library.js").touch()
    (tmp_path / ".env").touch()

    context = load_project_context(tmp_path)

    assert "Uses React" in context
    assert "- src/dog.ts" in context
    assert "class Dog" in context
    assert "library.js" not in context
    assert ".env" not in context


def test_missing_project_file_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="PROJECT.md"):
        load_project_context(tmp_path)


def test_example_description_loads():
    folder = config.ROOT / "examples"
    assert "TypeScript" in load_project_context(folder)
