"""실행 기록 JSON Lines 읽기 + 레코드 형식 검증 (보고서·예산표 CLI 공용)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Sequence

from src.runner.runlog import validate_record


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _scoring_fields(record: dict) -> list:
    """채점기가 읽지만 runlog.validate_record가 보지 않는 필드 검사."""
    errors = []
    ledger = record["ledger"]
    if not (isinstance(ledger, dict) and _is_int(ledger.get("balance_before")) and _is_int(ledger.get("balance_after"))):
        errors.append("ledger.balance_before/balance_after는 정수여야 함")
    if not _is_int(record["seed"]):
        errors.append(f"seed가 정수가 아님: {record['seed']!r}")
    if not isinstance(record["cost"].get("latency_ms"), list):
        errors.append("cost.latency_ms는 목록이어야 함")
    return errors


def check_record(record: object) -> list:
    """runlog 형식 검사 + 채점용 필드 검사. 형식이 깨져 검사 중 예외가 나도 오류 문자열로 돌려준다."""
    try:
        errors = validate_record(record)
        return errors or _scoring_fields(record)
    except (TypeError, AttributeError, KeyError) as exc:
        return [f"레코드 구조 오류 ({type(exc).__name__}: {exc})"]


def _parse_lines(path: Path, lines: Sequence[str]) -> tuple:
    records, errors = [], []
    for lineno, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"{path}:{lineno}: JSON 형식 오류 ({exc.msg})")
            continue
        problems = check_record(record)
        errors += [f"{path}:{lineno}: {p}" for p in problems]
        if not problems:
            records.append(record)
    return records, errors


def load_records(paths: Sequence[Path]) -> tuple:
    """(형식이 맞는 레코드 목록, 오류 목록). 오류는 '파일:줄: 내용' 형식이며 하나라도 있으면 채점하지 않는다."""
    records, errors = [], []
    for path in paths:
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            errors.append(f"{path}: 읽을 수 없음 ({exc})")
            continue
        file_records, file_errors = _parse_lines(path, lines)
        records += file_records
        errors += file_errors
    return records, errors
