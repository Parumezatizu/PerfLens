from datetime import timezone
from pathlib import Path

import pytest

from perflens import StatusDocument, StatusReadError, StatusReader


FIXTURES = Path(__file__).parent / "fixtures"


def test_reads_json_and_preserves_nested_status_values() -> None:
    document = StatusReader(FIXTURES).read("status.json")

    assert document.format == "json"
    assert document.source_path == (FIXTURES / "status.json").resolve()
    assert document.read_at.tzinfo == timezone.utc
    assert document.values["status"] == {"phase": "capturing", "sources": ["presentmon"]}
    assert document.raw_mapping == document.values
    assert document.raw_text.startswith("{")


def test_reads_key_value_and_safely_converts_scalars() -> None:
    document = StatusReader(FIXTURES).read("status.txt")

    assert document.format == "key_value"
    assert document.values == {
        "status": "capturing",
        "pid": 4321,
        "active": True,
        "temperature": 64.5,
        "error": None,
        "command": "echo never-execute",
    }
    assert document.raw_mapping["active"] == "true"


@pytest.mark.parametrize("path", ["../outside.txt", "/tmp/outside.txt"])
def test_rejects_paths_outside_base_directory(path: str) -> None:
    with pytest.raises(StatusReadError):
        StatusReader(FIXTURES).read(path)


@pytest.mark.parametrize("content", ["", "missing separator", "=value", "a=1\na=2"])
def test_rejects_invalid_key_value(tmp_path: Path, content: str) -> None:
    path = tmp_path / "status.txt"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(StatusReadError):
        StatusReader(tmp_path).read("status.txt")


def test_rejects_non_object_json(tmp_path: Path) -> None:
    path = tmp_path / "status.json"
    path.write_text('["capturing"]', encoding="utf-8")

    with pytest.raises(StatusReadError):
        StatusReader(tmp_path).read("status.json")


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_rejects_non_finite_json_numbers(tmp_path: Path, constant: str) -> None:
    path = tmp_path / "status.json"
    path.write_text(f'{{"value": {constant}}}', encoding="utf-8")

    with pytest.raises(StatusReadError):
        StatusReader(tmp_path).read("status.json")


def test_rejects_nul_path_with_status_error() -> None:
    with pytest.raises(StatusReadError):
        StatusReader(FIXTURES).read("status\0.json")


def test_rejects_status_file_over_configured_size_limit(tmp_path: Path) -> None:
    path = tmp_path / "status.txt"
    path.write_text("key=" + "x" * 32, encoding="utf-8")

    with pytest.raises(StatusReadError, match="大きすぎます"):
        StatusReader(tmp_path, max_bytes=16).read("status.txt")


def test_rejects_deep_json_status_without_recursion_error(tmp_path: Path) -> None:
    path = tmp_path / "status.json"
    path.write_text(
        "{" + '"nested":{' * 1000 + '"value": null' + "}" * 1001,
        encoding="utf-8",
    )

    with pytest.raises(StatusReadError, match="深すぎます"):
        StatusReader(tmp_path).read("status.json")


def test_rejects_symlink_loop_with_status_error(tmp_path: Path) -> None:
    loop = tmp_path / "loop"
    try:
        loop.symlink_to("loop")
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"この環境ではシンボリックリンクを作成できません: {exc}")

    with pytest.raises(StatusReadError):
        StatusReader(tmp_path).read("loop")


def test_status_document_preserves_initial_positional_arguments() -> None:
    existing = StatusReader(FIXTURES).read("status.json")
    document = StatusDocument(
        existing.source_path,
        existing.read_at,
        existing.format,
        existing.values,
        existing.raw_mapping,
    )

    assert document.raw_text == ""
