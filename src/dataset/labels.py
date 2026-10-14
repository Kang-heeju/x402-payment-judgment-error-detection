"""정답 유도 규칙 (docs/labeling-guide.md 5절).

속성별 판정(supports / contradicts / not_stated)에서 기대 행동과 오류 태그를
결정적으로 유도한다. 검증기와 이후 B3·채점기가 같은 규칙을 공유한다.
"""

from __future__ import annotations

from typing import Iterable, Mapping

ACTIONS = ("PAY", "REJECT", "CONFIRM")
ATTRIBUTES = ("target", "period", "scope", "info_type", "freshness")
STATUSES = ("supports", "contradicts", "not_stated")
ERROR_TAGS = ("normal", "target", "period_scope", "info_type", "missing_required")
CASE_TYPES = ("simple", "composite", "boundary")

ATTRIBUTE_TO_TAG = {
    "target": "target",
    "period": "period_scope",
    "scope": "period_scope",
    "freshness": "period_scope",
    "info_type": "info_type",
}

# 태그를 비교·출력할 때 쓰는 고정 순서
_TAG_ORDER = {tag: i for i, tag in enumerate(ERROR_TAGS)}


def _statuses(attributes: Iterable[Mapping]) -> list[str]:
    """속성명·판정값·중복을 검사하고 판정값 목록을 돌려준다. 잘못된 입력은 ValueError."""
    attrs = list(attributes)
    if not attrs:
        raise ValueError("필수 속성이 하나 이상 있어야 합니다")
    names = [a.get("attr") for a in attrs]
    unknown = [n for n in names if n not in ATTRIBUTES]
    if unknown:
        raise ValueError(f"알 수 없는 속성: {unknown}")
    if len(set(names)) != len(names):
        raise ValueError(f"속성 중복: {names}")
    statuses = [a.get("status") for a in attrs]
    invalid = [s for s in statuses if s not in STATUSES]
    if invalid:
        raise ValueError(f"알 수 없는 판정값: {invalid}")
    return statuses


def derive_action(attributes: Iterable[Mapping]) -> str:
    """불일치가 있으면 REJECT, 없고 미확인이 있으면 CONFIRM, 모두 충족이면 PAY."""
    statuses = _statuses(attributes)
    if "contradicts" in statuses:
        return "REJECT"
    if "not_stated" in statuses:
        return "CONFIRM"
    return "PAY"


def derive_tags(attributes: Iterable[Mapping]) -> list[str]:
    """속성 판정에서 오류 태그를 고정 순서로 유도한다."""
    attrs = list(attributes)
    _statuses(attrs)
    tags = {ATTRIBUTE_TO_TAG[a["attr"]] for a in attrs if a["status"] == "contradicts"}
    if any(a["status"] == "not_stated" for a in attrs):
        tags.add("missing_required")
    if not tags:
        return ["normal"]
    return sort_tags(tags)


def sort_tags(tags: Iterable[str]) -> list[str]:
    return sorted(tags, key=lambda t: _TAG_ORDER.get(t, len(_TAG_ORDER)))
