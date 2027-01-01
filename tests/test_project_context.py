import pytest

import config
from project_context import choose_sources, load_project_context


def test_context_has_description_and_real_files(tmp_path):
    (tmp_path / "PROJECT.md").write_text("Uses React", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "dog.ts").write_text("class Dog", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "library.js").touch()
    (tmp_path / ".env").touch()

    context, shown = load_project_context(tmp_path)

    assert "Uses React" in context
    assert "- src/dog.ts" in context
    assert "class Dog" in context
    assert shown == {"src/dog.ts"}
    assert "library.js" not in context
    assert ".env" not in context


SOURCES = {
    "src/addDog.ts": "export function addDog() {}",
    "src/breed.test.ts": 'import { breed } from "./breed";',
    "src/breed.ts": 'import { rest } from "./rest";\nexport function breed() {}',
    "src/dog.ts": "export interface Dog {}",
    "src/rest.test.ts": 'import { rest } from "./rest";',
    "src/rest.ts": 'import { Dog } from "./dog";\nexport function rest() {}',
}


def test_files_of_the_task_come_first():
    assert list(choose_sources(SOURCES, "Change rest")) == [
        "src/rest.test.ts",  # named in the task
        "src/rest.ts",
        "src/dog.ts",  # used by it
        "src/breed.test.ts",  # may break
        "src/breed.ts",
        "src/addDog.ts",
    ]
    # An error shows which file is needed.
    error = "src/addDog.ts(1,1): error TS2741"
    assert list(choose_sources(SOURCES, "Change rest", error))[0] == "src/addDog.ts"


def test_tests_leave_room_for_code(monkeypatch):
    monkeypatch.setattr("project_context.MAX_TEST_LENGTH", 30)

    chosen = choose_sources(SOURCES, "Change rest")

    assert "src/rest.test.ts" in chosen
    assert "src/breed.test.ts" not in chosen
    assert "src/addDog.ts" in chosen


def test_only_exports_of_other_files_are_shown(tmp_path, monkeypatch):
    monkeypatch.setattr("project_context.MAX_SOURCE_LENGTH", 60)
    (tmp_path / "PROJECT.md").touch()
    (tmp_path / "src").mkdir()
    for name in ("play", "rest"):
        code = f"export function {name}(dog: Dog): Dog {{\n  secret_{name}();\n}}"
        (tmp_path / "src" / f"{name}.ts").write_text(code, encoding="utf-8")

    context, shown = load_project_context(tmp_path, "Change rest")

    assert shown == {"src/rest.ts"}
    assert "secret_rest" in context
    assert "export function play(dog: Dog): Dog" in context
    assert "secret_play" not in context


def test_missing_project_file_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="PROJECT.md"):
        load_project_context(tmp_path)


def test_example_description_loads():
    folder = config.ROOT / "examples"
    assert "TypeScript" in load_project_context(folder)[0]


def test_components_are_read_with_their_props(tmp_path, monkeypatch):
    (tmp_path / "PROJECT.md").touch()
    (tmp_path / "src").mkdir()
    card = (
        "interface CardProps {\n  name: string;\n}\n\n"
        "export function Card({ name }: CardProps) {\n  return <p>{name}</p>;\n}"
    )
    (tmp_path / "src" / "Card.tsx").write_text(card, encoding="utf-8")
    app = 'import { Card } from "./Card";\nexport function App() {}'
    (tmp_path / "src" / "App.tsx").write_text(app, encoding="utf-8")

    _, shown = load_project_context(tmp_path, "Change Card")
    assert shown == {"src/Card.tsx", "src/App.tsx"}

    monkeypatch.setattr("project_context.MAX_SOURCE_LENGTH", 0)
    context, _ = load_project_context(tmp_path, "Change Card")
    assert "name: string;" in context
    assert "export function Card({ name }: CardProps)" in context
    assert "<p>" not in context
