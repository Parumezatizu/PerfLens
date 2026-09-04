"""Safe readers for provisional JSON and key=value status files."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal


StatusFormat = Literal["json", "key_value"]
Scalar = str | bool | int | float | None
DEFAULT_MAX_STATUS_BYTES = 8 * 1024 * 1024


class StatusReadError(ValueError):
    """Raised for unsafe paths or invalid status documents."""


@dataclass(frozen=True, slots=True)
class StatusDocument:
    source_path: Path
    read_at: datetime
    format: StatusFormat
    values: dict[str, Any]
    raw_mapping: dict[str, Any]
    raw_text: str = ""


class StatusReader:
    """Read status documents confined to a configured directory."""

    def __init__(
        self,
        base_directory: str | Path,
        *,
        max_bytes: int = DEFAULT_MAX_STATUS_BYTES,
    ) -> None:
        try:
            self._base_directory = Path(base_directory).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise StatusReadError(f"status基準ディレクトリが不正です: {exc}") from exc
        if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes <= 0:
            raise StatusReadError("statusファイルの最大サイズは1以上の整数である必要があります")
        self._max_bytes = max_bytes

    def read(self, relative_path: str | Path) -> StatusDocument:
        try:
            requested = Path(relative_path)
        except (OSError, RuntimeError, ValueError) as exc:
            raise StatusReadError(f"statusファイルのパスが不正です: {exc}") from exc
        if requested.is_absolute():
            raise StatusReadError("statusファイルには相対パスを指定してください")
        try:
            source_path = (self._base_directory / requested).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise StatusReadError(f"statusファイルのパスを解決できません: {exc}") from exc
        if not source_path.is_relative_to(self._base_directory):
            raise StatusReadError("statusファイルが許可ディレクトリ外を指しています")
        try:
            if source_path.stat().st_size > self._max_bytes:
                raise StatusReadError(
                    f"statusファイルが大きすぎます（上限: {self._max_bytes} bytes）"
                )
            content = source_path.read_text(encoding="utf-8-sig")
        except StatusReadError:
            raise
        except (OSError, UnicodeError) as exc:
            raise StatusReadError(f"statusファイルを読み取れません: {source_path}: {exc}") from exc
        if not content.strip():
            raise StatusReadError("statusファイルが空です")

        if source_path.suffix.casefold() == ".json" or content.lstrip().startswith("{"):
            values = self._read_json(content)
            return StatusDocument(
                source_path, datetime.now(timezone.utc), "json", values, dict(values), content
            )
        values, raw = self._read_key_value(content)
        return StatusDocument(source_path, datetime.now(timezone.utc), "key_value", values, raw, content)

    @staticmethod
    def _read_json(content: str) -> dict[str, Any]:
        try:
            value = json.loads(
                content,
                parse_constant=lambda constant: (_ for _ in ()).throw(
                    ValueError(f"非有限値は使用できません: {constant}")
                ),
            )
        except (json.JSONDecodeError, ValueError) as exc:
            raise StatusReadError(f"JSON statusが不正です: {exc}") from exc
        except RecursionError as exc:
            raise StatusReadError("JSON statusの入れ子が深すぎます") from exc
        if not isinstance(value, dict):
            raise StatusReadError("JSON statusの最上位はobjectである必要があります")
        try:
            finite = StatusReader._all_numbers_finite(value)
        except RecursionError as exc:
            raise StatusReadError("JSON statusの入れ子が深すぎます") from exc
        if not finite:
            raise StatusReadError("JSON statusに非有限値は使用できません")
        return value

    @staticmethod
    def _all_numbers_finite(value: Any) -> bool:
        if isinstance(value, float):
            return math.isfinite(value)
        if isinstance(value, dict):
            return all(StatusReader._all_numbers_finite(item) for item in value.values())
        if isinstance(value, list):
            return all(StatusReader._all_numbers_finite(item) for item in value)
        return True

    @classmethod
    def _read_key_value(cls, content: str) -> tuple[dict[str, Scalar], dict[str, str]]:
        values: dict[str, Scalar] = {}
        raw: dict[str, str] = {}
        for line_number, line in enumerate(content.splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if "=" not in stripped:
                raise StatusReadError(f"{line_number}行目がkey=value形式ではありません")
            key, raw_value = (part.strip() for part in stripped.split("=", 1))
            if not key:
                raise StatusReadError(f"{line_number}行目のkeyが空です")
            if key in raw:
                raise StatusReadError(f"{line_number}行目でkeyが重複しています: {key}")
            raw[key] = raw_value
            values[key] = cls._convert_scalar(raw_value)
        if not values:
            raise StatusReadError("statusファイルにkey=valueがありません")
        return values, raw

    @staticmethod
    def _convert_scalar(value: str) -> Scalar:
        lowered = value.casefold()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
        if lowered in {"null", "none"}:
            return None
        try:
            return int(value, 10)
        except ValueError:
            pass
        try:
            number = float(value)
            return number if math.isfinite(number) else value
        except ValueError:
            return value
