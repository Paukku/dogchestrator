from changes import describe_change, find_removed_tests
from schemas.task_result import SourceFile


def test_new_file_is_shown_whole(tmp_path):
    text = describe_change(SourceFile(path="dog.ts", content="a\nb"), tmp_path)

    assert "(new)" in text
    assert "a\nb" in text


def test_existing_file_is_shown_as_changes(tmp_path):
    (tmp_path / "dog.ts").write_text("name\nbreed\n", encoding="utf-8")

    text = describe_change(
        SourceFile(path="dog.ts", content="name\nage\n"), tmp_path
    )

    assert "-breed" in text
    assert "+age" in text


def test_removed_tests_are_found(tmp_path):
    (tmp_path / "dog.test.ts").write_text(
        """it("has a name", () => {}); it('has a breed', () => {});""",
        encoding="utf-8",
    )
    new = SourceFile(path="dog.test.ts", content="it('has a name', () => {})")

    assert find_removed_tests(new, tmp_path) == ["has a breed"]
