"""JSON Schema(Draft 2020-12) 하위 집합 검사기 — 표준 라이브러리만 사용.

schema/case.schema.json이 쓰는 키워드만 지원한다:
$ref(#/$defs/…), type, const, enum, required, properties, additionalProperties(false),
items, minItems, maxItems, uniqueItems, minLength, pattern, minimum.
지원하지 않는 키워드가 스키마에 있으면 ValueError로 알린다(조용히 무시하지 않음).
"""

from __future__ import annotations

import json
import re
from typing import Any, Mapping

SUPPORTED = {
    "$schema", "$id", "$ref", "$defs", "title", "description", "type", "const", "enum", "required",
    "properties", "additionalProperties", "items", "minItems", "maxItems", "uniqueItems",
    "minLength", "pattern", "minimum",
}
TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _same(a: Any, b: Any) -> bool:
    """JSON 의미의 동등성 (True != 1)."""
    return type(a) is type(b) and a == b


def _resolve(ref: str, root: Mapping) -> Mapping:
    if not ref.startswith("#/$defs/"):
        raise ValueError(f"지원하지 않는 $ref: {ref}")
    return root["$defs"][ref[len("#/$defs/"):]]


def check(instance: Any, schema: Mapping, root: Mapping | None = None, path: str = "$") -> list[str]:
    """instance가 schema를 어기는 지점을 '경로: 문제' 문자열 목록으로 돌려준다."""
    root = root if root is not None else schema
    unknown = set(schema) - SUPPORTED
    if unknown:
        raise ValueError(f"{path}: 지원하지 않는 스키마 키워드 {sorted(unknown)}")
    if "$ref" in schema:
        return check(instance, _resolve(schema["$ref"], root), root, path)

    errors: list[str] = []
    expected = schema.get("type")
    if expected and not TYPES[expected](instance):
        return [f"{path}: 타입은 {expected}이어야 함 (현재 {type(instance).__name__})"]
    if "const" in schema and not _same(instance, schema["const"]):
        errors.append(f"{path}: 값은 {json.dumps(schema['const'], ensure_ascii=False)}이어야 함")
    if "enum" in schema and not any(_same(instance, e) for e in schema["enum"]):
        errors.append(f"{path}: 값은 {schema['enum']} 중 하나여야 함")

    if isinstance(instance, str):
        if len(instance) < schema.get("minLength", 0):
            errors.append(f"{path}: 길이는 {schema['minLength']} 이상이어야 함")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: 형식 {schema['pattern']} 불일치")
    if TYPES["number"](instance) and "minimum" in schema and instance < schema["minimum"]:
        errors.append(f"{path}: {schema['minimum']} 이상이어야 함")

    if isinstance(instance, list):
        if len(instance) < schema.get("minItems", 0):
            errors.append(f"{path}: 항목 수는 {schema['minItems']} 이상이어야 함")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: 항목 수는 {schema['maxItems']} 이하여야 함")
        if schema.get("uniqueItems"):
            seen = [json.dumps(v, sort_keys=True) for v in instance]
            if len(seen) != len(set(seen)):
                errors.append(f"{path}: 항목이 중복됨")
        if "items" in schema:
            for i, item in enumerate(instance):
                errors += check(item, schema["items"], root, f"{path}[{i}]")

    if isinstance(instance, dict):
        for name in schema.get("required", []):
            if name not in instance:
                errors.append(f"{path}: 필수 필드 누락 '{name}'")
        props = schema.get("properties", {})
        for name, value in instance.items():
            if name in props:
                errors += check(value, props[name], root, f"{path}.{name}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: 허용되지 않은 필드 '{name}'")
    return errors
