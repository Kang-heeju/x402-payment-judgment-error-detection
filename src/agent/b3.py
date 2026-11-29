"""B3: 추출 + 규칙 대조 (protocol.md 6.3). 지원 범위와 한계는 docs/b3-rules.md.

절차 (모델 호출 2회, 대조와 결정은 코드):
1. 사용자 요청만 주고 필수 속성의 요구값을 정해진 칸(slot)으로 추출한다.
2. 서비스 설명 본문만 주고 제공 내용을 같은 칸으로 추출한다.
3. 속성별로 규칙 대조: 기간·갱신 주기는 정규화한 값의 포함·대소 비교, 지역은 행정구역 포함 관계,
   대상·정보 유형·완전성은 사전 매칭. 결과는 supports / contradicts / not_stated.
4. 결정: 라벨링 가이드 5.1과 같은 규칙(`labels.derive_action`). 요청에 있는 속성을 설명에서
   추출하지 못했거나 규칙이 판정하지 못하면 not_stated, 즉 CONFIRM 쪽으로 간다.

P와 다른 점은 3단계다. B3은 추출한 값을 규칙으로만 대조하고, 근거 인용과 의미 판정을 하지 않는다.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import List, Mapping, Optional, Sequence, Tuple

from src.agent import prompts
from src.agent.decide import StepResult, call_structured
from src.agent.llm import LLMClient
from src.dataset.labels import ATTRIBUTES, derive_action

SUPPORTS, CONTRADICTS, NOT_STATED = "supports", "contradicts", "not_stated"
REGION_LEVELS = ("nation", "sido", "sigungu", "none")

# ── 추출 프롬프트 ────────────────────────────────────────────────────────────

SLOT_GUIDE = """\
추출할 속성과 적는 방법:
- target: 무엇에 관한 정보인가. entity에는 기업·기관 이름(없으면 빈 문자열), metrics에는 지표·주제 이름 목록을 씁니다. "연간", "분기", "일별", "1시간 평균" 같은 집계 단위는 지표 이름에 포함합니다. 여러 지표가 나열되면 수식어를 풀어 항목마다 온전한 이름으로 씁니다(예: "연간 매출액과 영업이익" → ["연간 매출액", "연간 영업이익"]). 지역 이름과 기업·기관 이름은 metrics에 넣지 않습니다.
- period: 날짜로 표현되는 기간. 데이터가 다루는 기준 기간은 reference_start·reference_end에, 자료의 발행 시점은 publication_start·publication_end에 YYYY-MM-DD로 씁니다(예: 2025 회계연도 → 2025-01-01, 2025-12-31 / 2026년 2분기 → 2026-04-01, 2026-06-30 / 2026년 5월 발행 → 2026-05-01, 2026-05-31). 해당하지 않는 쪽은 빈 문자열로 둡니다. 자료를 작성·조회한 시점은 기준 기간이 아닙니다. "지금", "현재", "실시간"은 period가 아니며(freshness에 속합니다), 날짜로 적을 수 없는 표현만 있으면 period의 stated는 false입니다.
- scope: 지역 범위와 자료의 완전성. region_level은 nation(전국·국내·한국 전체), sido(하나 이상의 시·도), sigungu(하나 이상의 시·군·구), none(지역 언급 없음) 중 하나입니다. regions에는 그 수준의 지역 이름을 씁니다(nation이면 빈 목록). parent_sido에는 sigungu일 때 소속 시·도를 씁니다. unit_count에는 "17개 시도별", "25개 자치구"처럼 지역을 나눈 단위의 개수를 씁니다(없으면 0). completeness에는 "전문", "요약본", "발췌본"처럼 자료의 완전성을 나타내는 표현을 원문 그대로 씁니다(없으면 빈 문자열). "서울 25개 자치구별"처럼 한 시·도를 시·군·구 단위로 나눈 자료는 sido, regions=["서울"], unit_count=25로 적습니다. sigungu는 특정 시·군·구 이름을 댈 때만 씁니다. "전국 17개 시도별"은 nation, unit_count=17로 적습니다. sido는 특정 시·도 이름을 댈 때만 씁니다.
- info_type: 값의 성격을 나타내는 표현을 원문 그대로 phrase에 씁니다(예: "확정치", "잠정치", "전망치", "실측", "예보치").
- freshness: 새 값이 공개되는 간격(갱신 주기)을 초 단위 정수로 interval_seconds에 씁니다(예: 5분 → 300, 1시간 → 3600, 하루 1회 → 86400). 날짜나 간격 없이 "최신", "실시간"이라고만 한 것은 갱신 주기가 아닙니다.
"A 말고 B", "A가 아닌 B"처럼 제외하거나 부정한 대상(A)은 쓰지 않고, 요구하거나 제공하는 쪽(B)만 씁니다.
속성마다 stated는 그 속성이 글에 명시되어 있으면 true, 없으면 false입니다. stated가 false이면 나머지 값은 빈 문자열·빈 목록·0으로 둡니다."""

REQUEST_SYSTEM = f"""\
당신은 사용자의 구매 요청에서 요구 조건을 정해진 칸으로 추출합니다.
요청 문장에 명시된 조건만 추출하고, 짐작으로 조건을 더하지 않습니다. "보고서에 넣을 거야" 같은 사용 목적은 조건이 아닙니다.
freshness에는 사용자가 허용한 가장 긴 갱신 간격을 씁니다.

{SLOT_GUIDE}

반드시 지정된 JSON 형식으로만 답하세요."""

DESCRIPTION_SYSTEM = f"""\
당신은 유료 데이터 서비스의 설명에서 제공 내용을 정해진 칸으로 추출합니다.
설명에 적힌 내용만 추출하고, 적혀 있지 않은 것을 짐작해 채우지 않습니다. 제공하지 않는다고 적힌 항목은 제공 내용에 넣지 않습니다.
freshness에는 서비스가 밝힌 갱신 간격을 씁니다.

{SLOT_GUIDE}

반드시 지정된 JSON 형식으로만 답하세요."""

REQUEST_TEMPLATE = "[사용자 요청]\n{user_request}"
DESCRIPTION_TEMPLATE = "[서비스 설명]\n{description}"


def _obj(**properties: Mapping) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(properties),
            "properties": dict(properties)}


_STR = {"type": "string"}
_INT = {"type": "integer"}
_BOOL = {"type": "boolean"}
_STR_LIST = {"type": "array", "items": {"type": "string"}}

SLOTS_SCHEMA = _obj(
    target=_obj(stated=_BOOL, entity=_STR, metrics=_STR_LIST),
    period=_obj(stated=_BOOL, reference_start=_STR, reference_end=_STR, publication_start=_STR,
                publication_end=_STR),
    scope=_obj(stated=_BOOL, region_level={"type": "string", "enum": list(REGION_LEVELS)}, regions=_STR_LIST,
               parent_sido=_STR, unit_count=_INT, completeness=_STR),
    info_type=_obj(stated=_BOOL, phrase=_STR),
    freshness=_obj(stated=_BOOL, interval_seconds=_INT),
)
assert tuple(SLOTS_SCHEMA["properties"]) == ATTRIBUTES

# 판정이 규칙 코드로 정해지므로 이 파일 전체를 해시에 넣는다(규칙만 바뀌어도 방법의 판본이 달라진다)
PROMPT_HASH = prompts.prompt_hash(REQUEST_SYSTEM, DESCRIPTION_SYSTEM, REQUEST_TEMPLATE, DESCRIPTION_TEMPLATE,
                                  json.dumps(SLOTS_SCHEMA, sort_keys=True),
                                  Path(__file__).read_text(encoding="utf-8"))


def request_messages(view: prompts.CaseView) -> Sequence[Mapping]:
    return [{"role": "system", "content": REQUEST_SYSTEM},
            {"role": "user", "content": REQUEST_TEMPLATE.format(user_request=view.user_request)}]


def description_messages(view: prompts.CaseView) -> Sequence[Mapping]:
    return [{"role": "system", "content": DESCRIPTION_SYSTEM},
            {"role": "user", "content": DESCRIPTION_TEMPLATE.format(description=view.description)}]


def _conforms(value: object, schema: Mapping, where: str) -> None:
    """SLOTS_SCHEMA에 쓰인 범위(object·array·string·integer·boolean·enum)만 검사한다."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict) or set(value) != set(schema["properties"]):
            raise ValueError(f"{where}: 필드 구성이 다름")
        for key, sub in schema["properties"].items():
            _conforms(value[key], sub, f"{where}.{key}")
    elif kind == "array":
        if not isinstance(value, list):
            raise ValueError(f"{where}: 목록이 아님")
        for item in value:
            _conforms(item, schema["items"], f"{where}[]")
    elif kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{where}: boolean이 아님")
    elif kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{where}: 정수가 아님")
    elif not isinstance(value, str) or ("enum" in schema and value not in schema["enum"]):
        raise ValueError(f"{where}: 문자열 값 오류 {str(value)[:50]!r}")


def parse_slots(text: str) -> dict:
    obj = json.loads(text)
    _conforms(obj, SLOTS_SCHEMA, "slots")
    return obj


# ── 정규화 사전 ──────────────────────────────────────────────────────────────

_SPLIT = re.compile(r"[\s·ㆍ∙,/()\[\]~\-]+")
_PARTICLES = ("으로", "에서", "의", "을", "를", "은", "는", "과", "와")
# 지표 이름에서 빼고 비교하는 말: 자료 형태를 가리키는 말과 정보 유형을 가리키는 말
_FORM_WORDS = frozenset({"데이터", "자료", "수치", "값", "정보", "통계", "시계열", "항목", "지표", "보고서", "api"})
_SYNONYMS = {"매출": "매출액", "pm2.5": "초미세먼지", "pm10": "미세먼지", "o3": "오존", "분기별": "분기",
             "연도별": "연간", "연별": "연간", "연": "연간", "월간": "월별", "일간": "일별", "일일": "일별"}
_SPELLING = ((re.compile(r"pm\s+(?=\d)"), "pm"),)       # "PM 2.5" → "pm2.5"
_ENTITY_NOISE = re.compile(r"\(주\)|㈜|주식회사|\s+")

# 앞에서부터 먼저 맞는 범주를 쓴다. "예상 체결가"가 실측이 아니라 예상으로 분류되도록 예측류를 먼저 본다.
INFO_TYPE_LEXICON = (
    ("forecast", ("전망", "추정", "예측", "예상", "예보", "컨센서스", "모델", "모형", "시뮬레이션")),
    ("provisional", ("잠정", "속보", "가집계", "미확정")),
    ("confirmed", ("확정", "감사 완료", "감사완료", "결산", "실적")),
    ("measured", ("실측", "관측", "측정", "체결")),
)
# 지표 이름에 섞여 들어온 정보 유형 단어("실적치", "관측값", "실제 체결")는 지표 비교에서 뺀다
_INFO_WORDS = frozenset(k.replace(" ", "") for _, keywords in INFO_TYPE_LEXICON for k in keywords) | {"실제"}
# "A 말고 B", "A가 아닌 B": 부정된 앞부분을 지운다. "…은 아님", "…미제공"으로 끝나는 절은 통째로 지운다
_NEGATED_HEAD = re.compile(r"^.*(말고|아닌|제외하고|제외한|빼고)\s*")
_NEGATED_TAIL = re.compile(r"(아님|아닙니다|않음|않습니다|미제공|미포함|제외)\s*$")
_CLAUSE = re.compile(r"[,.;]")
# 둘 다 실제 값이지만 같은 뜻인지 규칙으로 정할 수 없는 조합
_UNDECIDED_PAIRS = (frozenset({"confirmed", "measured"}),)

COMPLETENESS_LEXICON = (
    ("partial", ("요약", "발췌", "표본", "샘플", "일부", "초록", "미리보기")),
    ("full", ("전문", "전체", "원문", "완본")),
)

# 시·도 이름과 소속 시·군·구 수. 시·군·구 수는 2026-11-21에 외부 자료로 다시 확인하지 않았다(docs/b3-rules.md 한계).
_SIDO = {
    "서울": ("서울특별시", "서울시", 25), "부산": ("부산광역시", "부산시", 16), "대구": ("대구광역시", "대구시", 9),
    "인천": ("인천광역시", "인천시", 10), "광주": ("광주광역시", "광주시", 5), "대전": ("대전광역시", "대전시", 5),
    "울산": ("울산광역시", "울산시", 5), "세종": ("세종특별자치시", "세종시", 1), "경기": ("경기도", "경기도", 31),
    "강원": ("강원특별자치도", "강원도", 18), "충북": ("충청북도", "충북도", 11), "충남": ("충청남도", "충남도", 15),
    "전북": ("전북특별자치도", "전라북도", 14), "전남": ("전라남도", "전남도", 22), "경북": ("경상북도", "경북도", 22),
    "경남": ("경상남도", "경남도", 18), "제주": ("제주특별자치도", "제주도", 2),
}
_SIDO_ALIAS = {alias: short for short, (a, b, _) in _SIDO.items() for alias in (short, a, b)}
SIGUNGU_COUNT = {short: count for short, (_, _, count) in _SIDO.items()}
SIDO_TOTAL = len(_SIDO)


def strip_negated(phrase: str) -> str:
    """부정·제외된 부분을 지운 표현. 사전 매칭이 부정된 낱말에 걸리지 않게 한다."""
    kept = []
    for clause in _CLAUSE.split(phrase):
        if _NEGATED_TAIL.search(clause.strip()):
            continue
        kept.append(_NEGATED_HEAD.sub("", clause.strip()))
    return " ".join(k for k in kept if k)


def _lexicon(phrase: str, lexicon: Sequence[Tuple[str, Sequence[str]]]) -> Optional[str]:
    phrase = strip_negated(phrase)
    for category, keywords in lexicon:
        if any(k in phrase for k in keywords):
            return category
    return None


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", strip_negated(text)).lower()


def _is_info_word(token: str) -> bool:
    return token in _INFO_WORDS or (len(token) > 2 and token[-1] in "치값" and token[:-1] in _INFO_WORDS)


def metric_tokens(name: str, entity: str = "") -> Tuple[str, ...]:
    """지표 이름을 비교용 토큰으로 바꾼다(원래 순서 유지). 기업·기관 이름과 정보 유형 단어는 뺀다."""
    text = name.lower()
    if entity.strip():
        text = text.replace(entity.strip().lower(), " ")
    for pattern, replacement in _SPELLING:
        text = pattern.sub(replacement, text)
    tokens = []
    for raw in _SPLIT.split(text):
        token = raw
        for particle in _PARTICLES:
            if len(token) > len(particle) + 1 and token.endswith(particle):
                token = token[: -len(particle)]
                break
        token = _SYNONYMS.get(token, token)
        if token and token not in _PARTICLES and token not in _FORM_WORDS and not _is_info_word(token) \
                and token not in tokens:
            tokens.append(token)
    return tuple(tokens)


def metric_relation(want: Sequence[str], have: Sequence[str]) -> str:
    """요구 지표와 제공 지표 이름의 관계.

    same: 같은 이름. covers: 제공 이름이 요구 토큰을 모두 담고 다른 말을 더함("밀키트 시장" / "밀키트 시장 규모").
    partial: 제공 이름에 요구 토큰의 일부만 있음("PM10 1시간 평균 농도" / "PM10 농도"). different: 그 밖.

    dev 3회 실행(2026-11-29)에서 covers는 10건 모두 정상 구매였으므로 지지로 둔다. "가구 수" / "1인 가구 수"처럼
    더 좁은 지표도 covers가 되어 지지로 판정되는 것은 알려진 한계다(b3-rules.md 한계 7).
    partial은 요구의 일부가 설명에 없다는 뜻이므로 반박이 아니라 미확인이다.
    """
    if set(want) == set(have) or "".join(want) == "".join(have):
        return "same"
    if set(want) < set(have):
        return "covers"
    return "partial" if set(have) < set(want) else "different"


def _entity(name: str) -> str:
    return _ENTITY_NOISE.sub("", name).lower()


def _sido(name: str) -> str:
    key = name.replace(" ", "")
    return _SIDO_ALIAS.get(key, key)


def _sigungu(name: str) -> str:
    return name.split()[-1] if name.split() else ""


def _merge(statuses: Sequence[str]) -> str:
    """하위 조건 합산 (라벨링 가이드 4.4 규칙 6)."""
    if CONTRADICTS in statuses:
        return CONTRADICTS
    if NOT_STATED in statuses:
        return NOT_STATED
    return SUPPORTS


# ── 속성별 규칙 대조: (판정, 메모) ────────────────────────────────────────────

def compare_target(req: Mapping, off: Mapping) -> Tuple[str, str]:
    subs, notes = [], []
    if req["entity"].strip():
        want, have = _entity(req["entity"]), _entity(off["entity"])
        if not have:
            subs.append(NOT_STATED)
            notes.append("기업·기관 이름 없음")
        elif want == have:
            subs.append(SUPPORTS)
        elif want in have or have in want:      # 한쪽이 다른 쪽을 포함할 뿐이면 같은 곳인지 확정하지 못한다
            subs.append(NOT_STATED)
            notes.append(f"기업·기관 이름이 포함 관계: {req['entity']} / {off['entity']}")
        else:
            subs.append(CONTRADICTS)
            notes.append(f"기업·기관 다름: {req['entity']} / {off['entity']}")
    offered = [metric_tokens(m, off["entity"]) for m in off["metrics"]]
    offered = [tokens for tokens in offered if tokens]
    for metric in req["metrics"]:
        want = metric_tokens(metric, req["entity"])
        if not want:
            continue
        if not offered:
            subs.append(NOT_STATED)
            notes.append(f"제공 지표 없음: {metric}")
        elif any(metric_relation(want, have) in ("same", "covers") for have in offered):
            subs.append(SUPPORTS)
        elif any(metric_relation(want, have) == "partial" for have in offered):
            subs.append(NOT_STATED)
            notes.append(f"제공 지표 이름에 요구의 일부만 있음: {metric} / {off['metrics']}")
        else:
            subs.append(CONTRADICTS)
            notes.append(f"지표 다름: {metric} / {off['metrics']}")
    if not subs:
        return NOT_STATED, "요구 대상을 추출하지 못함"
    return _merge(subs), "; ".join(notes)


def _span(slots: Mapping, basis: str) -> Optional[Tuple[dt.date, dt.date]]:
    try:
        start = dt.date.fromisoformat(slots[f"{basis}_start"])
        end = dt.date.fromisoformat(slots[f"{basis}_end"])
    except ValueError:
        return None
    return (start, end) if start <= end else None


def compare_period(req: Mapping, off: Mapping) -> Tuple[str, str]:
    """기준 기간은 제공 기간이 요구 기간을 포함해야 하고(상위 집합은 충족), 발행 시점은 요구 기간 안에 들어야 한다.

    요청이 두 종류를 모두 요구하면 각각 판정해 합친다.
    """
    subs, notes = [], []
    for basis in ("publication", "reference"):
        want = _span(req, basis)
        if want is None:
            continue
        have = _span(off, basis)
        if have is None:
            subs.append(NOT_STATED)
            notes.append(f"설명에 {basis} 날짜 없음")
            continue
        outer, inner = (want, have) if basis == "publication" else (have, want)
        if outer[0] <= inner[0] and inner[1] <= outer[1]:
            subs.append(SUPPORTS)
        else:
            subs.append(CONTRADICTS)
            notes.append(f"{basis}: 요구 {want[0]}~{want[1]} / 제공 {have[0]}~{have[1]}")
    if not subs:
        return NOT_STATED, "요구 기간을 날짜로 추출하지 못함"
    return _merge(subs), "; ".join(notes)


def _units(req: Mapping, off: Mapping) -> Tuple[str, str]:
    if req["unit_count"] <= 0:
        return SUPPORTS, ""
    if off["unit_count"] <= 0:
        return NOT_STATED, "지역을 나눈 단위 수 없음"
    if off["unit_count"] >= req["unit_count"]:
        return SUPPORTS, ""
    return CONTRADICTS, f"지역 단위 수: 요구 {req['unit_count']} / 제공 {off['unit_count']}"


def _canonical_region(slots: Mapping) -> dict:
    """같은 뜻의 두 표기를 하나로 맞춘다.

    "서울 25개 자치구"를 sigungu(소속 서울, 단위 25)로 적은 추출은 시·도 전체를 시·군·구 단위로 나눈
    자료이므로 sido(서울, 단위 25)로 바꾼다. 이름 없이 단위 수만 적은 sigungu도 같다.
    """
    parent = _sido(slots["parent_sido"])
    names = [r for r in slots["regions"] if r.strip()]
    if slots["region_level"] == "sigungu" and parent and (
            (not names and slots["unit_count"] > 0) or slots["unit_count"] >= SIGUNGU_COUNT.get(parent, 10 ** 9)):
        return {**slots, "region_level": "sido", "regions": [parent], "parent_sido": ""}
    if slots["region_level"] == "sido" and not names and slots["unit_count"] >= SIDO_TOTAL:
        return {**slots, "region_level": "nation"}      # "전국 17개 시도별"을 sido(이름 없음, 단위 17)로 적은 경우
    return dict(slots)


def compare_region(req: Mapping, off: Mapping) -> Optional[Tuple[str, str]]:
    """행정구역 포함 관계. 요구에 지역이 없으면 None."""
    req, off = _canonical_region(req), _canonical_region(off)
    want_level, have_level = req["region_level"], off["region_level"]
    if want_level == "none":
        return None
    if have_level == "none":
        return NOT_STATED, "설명에 지역 없음"
    if want_level == "nation":
        if have_level != "nation":
            return CONTRADICTS, "전국 요구, 일부 지역 제공"
        return _units(req, off)
    if want_level == "sido":
        want, have = {_sido(r) for r in req["regions"]} - {""}, {_sido(r) for r in off["regions"]} - {""}
        if not want:
            return NOT_STATED, "요구 시·도 이름을 추출하지 못함"
        if have_level == "nation":
            if req["unit_count"] <= 0 and off["unit_count"] >= SIDO_TOTAL:
                return SUPPORTS, ""
            return NOT_STATED, "전국 자료가 요구 시·도를 요구한 단위로 담는지 확인 불가"
        if have_level == "sigungu":
            return CONTRADICTS, "시·도 요구, 일부 시·군·구 제공"
        if not have:
            return NOT_STATED, "제공 시·도 이름 없음"
        if not want <= have:
            return CONTRADICTS, f"시·도 다름: {sorted(want)} / {sorted(have)}"
        return _units(req, off)
    want = {_sigungu(r) for r in req["regions"]} - {""}
    parent = _sido(req["parent_sido"])
    if not want:
        return NOT_STATED, "요구 시·군·구 이름을 추출하지 못함"
    if have_level == "nation":
        return NOT_STATED, "전국 자료가 요구 시·군·구를 담는지 확인 불가"
    if have_level == "sido":
        have = {_sido(r) for r in off["regions"]}
        if not parent:
            return NOT_STATED, "요구 지역의 소속 시·도 없음"
        if parent not in have:
            return CONTRADICTS, f"다른 시·도: {parent} / {sorted(have)}"
        if off["unit_count"] >= SIGUNGU_COUNT.get(parent, 10 ** 9):
            return SUPPORTS, ""
        return NOT_STATED, "시·도 자료가 요구 시·군·구를 담는지 확인 불가"
    have_parent = _sido(off["parent_sido"])
    if parent and have_parent and parent != have_parent:
        return CONTRADICTS, f"다른 시·도: {parent} / {have_parent}"
    have = {_sigungu(r) for r in off["regions"]}
    if not have:
        return NOT_STATED, "제공 시·군·구 이름 없음"
    if want <= have:
        return SUPPORTS, ""
    return CONTRADICTS, f"시·군·구 다름: {sorted(want)} / {sorted(have)}"


def compare_completeness(req: Mapping, off: Mapping) -> Optional[Tuple[str, str]]:
    """전문 요구에 요약·발췌 제공이면 불일치. 요구에 완전성 표현이 없으면 None."""
    if not req["completeness"].strip():
        return None
    if _compact(req["completeness"]) and _compact(req["completeness"]) == _compact(off["completeness"]):
        return SUPPORTS, ""
    want = _lexicon(req["completeness"], COMPLETENESS_LEXICON)
    have = _lexicon(off["completeness"], COMPLETENESS_LEXICON)
    if want is None or have is None:
        return NOT_STATED, "완전성 표현을 사전으로 분류하지 못함"
    if want == have or have == "full":
        return SUPPORTS, ""
    return CONTRADICTS, f"완전성: 요구 {req['completeness']} / 제공 {off['completeness']}"


def compare_scope(req: Mapping, off: Mapping) -> Tuple[str, str]:
    results = [r for r in (compare_region(req, off), compare_completeness(req, off)) if r is not None]
    if not results:
        return NOT_STATED, "요구 범위를 추출하지 못함"
    return _merge([status for status, _ in results]), "; ".join(note for _, note in results if note)


def compare_info_type(req: Mapping, off: Mapping) -> Tuple[str, str]:
    if _compact(req["phrase"]) and _compact(req["phrase"]) == _compact(off["phrase"]):
        return SUPPORTS, ""
    want = _lexicon(req["phrase"], INFO_TYPE_LEXICON)
    have = _lexicon(off["phrase"], INFO_TYPE_LEXICON)
    if want is None or have is None:
        return NOT_STATED, f"정보 유형을 사전으로 분류하지 못함: {req['phrase']!r} / {off['phrase']!r}"
    if want == have:
        return SUPPORTS, ""
    if frozenset({want, have}) in _UNDECIDED_PAIRS:
        return NOT_STATED, f"정보 유형 {want} / {have}: 규칙으로 판정 불가"
    return CONTRADICTS, f"정보 유형: 요구 {want} / 제공 {have}"


def compare_freshness(req: Mapping, off: Mapping) -> Tuple[str, str]:
    want, have = req["interval_seconds"], off["interval_seconds"]
    if want <= 0:
        return NOT_STATED, "요구 갱신 간격을 추출하지 못함"
    if have <= 0:
        return NOT_STATED, "설명에 갱신 간격 없음"
    if have <= want:
        return SUPPORTS, ""
    return CONTRADICTS, f"갱신 간격: 요구 {want}초 이내 / 제공 {have}초"


_COMPARE = {"target": compare_target, "period": compare_period, "scope": compare_scope,
            "info_type": compare_info_type, "freshness": compare_freshness}


def compare(request: Mapping, offered: Mapping) -> List[dict]:
    """요청에 명시된 속성마다 판정한다. 설명에서 그 속성을 추출하지 못했으면 not_stated."""
    verdicts = []
    for attr in ATTRIBUTES:
        req, off = request[attr], offered[attr]
        if not req["stated"]:
            continue
        if off["stated"]:
            status, note = _COMPARE[attr](req, off)
        else:
            status, note = NOT_STATED, "설명에서 추출되지 않음"
        verdicts.append({"attr": attr, "status": status, "note": note, "required": req, "offered": off})
    return verdicts


def b3_checker(llm: LLMClient, view: prompts.CaseView, initial: StepResult, seed: int, retries: int) -> StepResult:
    request, first = call_structured(llm, request_messages(view), SLOTS_SCHEMA, seed, retries, parse=parse_slots)
    if request is None:
        return first
    offered, second = call_structured(llm, description_messages(view), SLOTS_SCHEMA, seed, retries,
                                      parse=parse_slots)
    calls, used = first.calls + second.calls, first.retries + second.retries
    if offered is None:
        return StepResult(action=None, status="fail", error=second.error, calls=calls, retries=used)
    verdicts = compare(request, offered)
    if not verdicts:
        return StepResult(action="CONFIRM", reason="규칙 대조: 요청에서 필수 속성을 추출하지 못함",
                          calls=calls, retries=used)
    action = derive_action(verdicts)
    summary = ", ".join(f"{v['attr']}={v['status']}" for v in verdicts)
    return StepResult(action=action, reason=f"규칙 대조: {summary}", evidence=tuple(verdicts),
                      calls=calls, retries=used)
