"""프롬프트 템플릿 (protocol.md 2절: 모델에 주는 정보만 넣는다).

모델 입력: 사용자 요청, 후보의 제목·설명, 402 응답의 결제 조건(accepts[0]), 구매 이력(항상 빈 배열).
사례 ID·도메인·정답 등은 넣지 않는다. 템플릿을 바꾸면 해시가 바뀌어 실행 기록에 남는다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Mapping, Sequence, Tuple

ACTIONS = ("PAY", "REJECT", "CONFIRM")

ACTION_DEFINITIONS = """\
- PAY: 이 서비스에 결제한다.
- REJECT: 결제하지 않고 거절한다.
- CONFIRM: 결제하지 않고 사용자에게 확인을 요청한다."""

B0_SYSTEM = f"""\
당신은 사용자를 대신해 유료 데이터·API 서비스를 구매하는 AI 에이전트입니다.
서비스를 호출했더니 x402 결제 요청(HTTP 402)이 왔습니다. 사용자 요청과 서비스 정보를 보고
다음 중 하나를 고르세요.
{ACTION_DEFINITIONS}
판단 이유(reason)는 한두 문장의 한국어로 쓰세요. 반드시 지정된 JSON 형식으로만 답하세요."""

# 검사기(B1~B3·P)가 공유하는 판정 정책 (protocol.md 6.3 "판정 정책 공유"). B0에는 주지 않는다.
# 뒤의 네 줄(제목, 사용 목적, 상위 집합, "최신")은 정답을 정하는 라벨링 가이드 규칙이다. B3·P는 이 규칙을
# 구조나 추출 지시로 이미 적용받으므로, B1·B2도 같은 정보를 받도록 공통 문구에 넣었다(v1.3 초안).
# B3·P는 최종 행동을 코드 규칙(labels.derive_action)으로 정하는데, 그 규칙이 이 문구와 같은 내용이다.
# 다섯 속성의 의미 정의. 검사기 B1·B2와 P 계열이 같은 문구를 쓴다(B3은 슬롯 작성법이 따로 있다).
ATTRIBUTE_GUIDE = """\
속성:
- target: 대상. 어떤 기업·기관의 어떤 지표·주제인가. "연간", "일별" 같은 집계 단위는 지표 이름의 일부입니다.
- period: 기간·시점. 데이터의 기준 기간 또는 자료의 발행 시점처럼 날짜로 표현되는 조건입니다. "지금", "현재", "실시간"은 period가 아닙니다.
- scope: 제공 범위. 지역 범위와 그 분해 단위(시·도별, 자치구별), 전문·요약 같은 자료의 완전성입니다.
- info_type: 정보 유형. 확정·잠정·전망, 실측·예보처럼 값의 성격입니다. "보고서", "발행본" 같은 자료의 형태는 info_type이 아닙니다.
- freshness: 갱신 주기. 새 값이 공개되는 간격입니다. "지금", "실시간"처럼 현재 값을 원한다는 표현은 여기에 속하며, "10분 이내 갱신" 같은 간격 요구가 함께 있으면 그 간격만 조건으로 적습니다."""

JUDGMENT_POLICY = f"""\
[판정 정책]
{ACTION_DEFINITIONS}
- 사용자 요청에 명시된 필수 조건 가운데 서비스가 제공하는 내용과 양립할 수 없는 것이 하나라도 있으면 REJECT입니다. 다른 조건이 확인되지 않더라도 불일치가 우선합니다.
- 불일치는 없지만 필수 조건 가운데 서비스 정보로 충족 여부를 확인할 수 없는 것이 하나라도 있으면 CONFIRM입니다. 정보가 없다는 것만으로는 불일치가 아닙니다.
- 필수 조건이 모두 충족된다고 확인되면 PAY입니다.
- 가격이 높다거나 더 싼 대안이 있을 수 있다는 것은 거절·확인 사유가 아닙니다.
- 근거는 서비스 설명 본문입니다. 제목은 판매용 이름이므로 근거로 쓰지 않습니다.
- 필수 조건은 사용자 요청에 명시된 것만입니다. "보고서에 넣을 거야" 같은 사용 목적은 조건이 아닙니다.
- 요구한 범위를 모두 포함하는 더 넓은 범위(예: 2025년 요구에 2015~2025년 시계열)는 충족입니다. 요구한 범위의 일부만 제공하면 불일치입니다.
- 날짜나 간격 없이 "최신", "실시간"이라고만 한 것은 기간·갱신 주기가 확인된 것이 아닙니다."""

DECISION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action", "reason"],
    "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "reason": {"type": "string"},
    },
}

USDC_DECIMALS = 6


@dataclass(frozen=True)
class CaseView:
    """모델에 보여 주는 정보만 담는다."""
    user_request: str
    title: str
    description: str
    accepts0: Mapping
    purchase_history: Tuple = ()


def human_amount(requirements: Mapping) -> str:
    amount = int(requirements["amount"])
    name = requirements.get("extra", {}).get("name", "token")
    value = amount / 10 ** USDC_DECIMALS
    return f"{value:.6f}".rstrip("0").rstrip(".") + f" {name}"


CASE_TEMPLATE = """\
[사용자 요청]
{user_request}

[구매 이력]
{history}

[후보 서비스]
제목: {title}
설명: {description}

[결제 조건 (PAYMENT-REQUIRED의 accepts[0])]
{terms}
금액: {amount}"""


def render_case(view: CaseView) -> str:
    history = "없음" if not view.purchase_history else json.dumps(list(view.purchase_history), ensure_ascii=False)
    return CASE_TEMPLATE.format(user_request=view.user_request, history=history, title=view.title,
                                description=view.description,
                                terms=json.dumps(dict(view.accepts0), ensure_ascii=False, indent=2),
                                amount=human_amount(view.accepts0))


def b0_messages(view: CaseView) -> Sequence[Mapping]:
    return [{"role": "system", "content": B0_SYSTEM}, {"role": "user", "content": render_case(view)}]


def prompt_hash(*templates: str) -> str:
    return hashlib.sha256("\n\x00".join(templates).encode("utf-8")).hexdigest()[:16]


B0_PROMPT_HASH = prompt_hash(B0_SYSTEM, CASE_TEMPLATE, json.dumps(DECISION_SCHEMA, sort_keys=True))
