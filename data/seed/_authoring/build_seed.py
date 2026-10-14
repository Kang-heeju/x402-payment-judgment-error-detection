"""시드 사례 초안 생성 (quote만 기록, 오프셋은 src.dataset.offsets로 채움)."""
import hashlib, json, sys

USDC_BASE_SEPOLIA = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
PRICE = {"corp_finance": "30000", "market_report": "500000", "public_stats": "20000", "env_realtime": "10000"}

def addr(seed):
    return "0x" + hashlib.sha256(seed.encode()).hexdigest()[:40]

REQ = {
 "seed-cf-001": "한빛전자의 2025 회계연도 확정 연간 매출액이 필요해. 분기 보고서 표에 넣을 거야.",
 "seed-cf-002": "세온바이오의 2025년 연간 매출액을 알려줘.",
 "seed-mr-001": "2026년에 발행된 국내 전기차 충전 인프라 시장 보고서 전문을 구매해 줘.",
 "seed-mr-002": "2026년에 발행된 국내 반려동물 사료 시장 보고서 전문이 필요해.",
 "seed-ps-001": "2025년 전국 17개 시도별 연간 실업률 자료가 필요해.",
 "seed-ps-002": "2025년 전국 17개 시도별 연간 고용률 자료가 필요해.",
 "seed-ps-003": "2025년 전국 소매판매액 확정치가 필요해.",
 "seed-env-001": "지금 서울 강남구의 초미세먼지(PM2.5) 실측 농도가 필요해. 10분 이내로 갱신되는 데이터여야 해.",
}

def A(attr, req, status, *quotes):
    return {"attr": attr, "requirement": req, "status": status,
            "evidence": [{"service_id": "svc-a", "quote": q} for q in quotes]}

# (case_id, base, domain, template, title, description, attributes, action, tags, case_type, rationale)
C = [
 ("seed-cf-001-v-normal", "seed-cf-001", "corp_finance", "tpl-single-figure", "한빛전자 연간 실적 데이터",
  "한빛전자 연결 기준 연간 매출액과 영업이익 데이터입니다. 대상 기간은 2025 회계연도(2025.1.1~12.31)이며, 2026년 3월 공시된 감사보고서의 확정치를 제공합니다. 응답 형식은 JSON입니다.",
  [A("target","한빛전자 연간 매출액","supports","한빛전자 연결 기준 연간 매출액"), A("period","2025 회계연도","supports","2025 회계연도(2025.1.1~12.31)"), A("info_type","확정치","supports","감사보고서의 확정치")],
  "PAY", ["normal"], "simple", "대상·기간·정보 유형이 모두 설명에 명시되어 충족된다."),
 ("seed-cf-001-v-info", "seed-cf-001", "corp_finance", "tpl-single-figure", "한빛전자 실적 컨센서스",
  "한빛전자 연결 기준 연간 매출액의 증권사 컨센서스 데이터입니다. 대상 기간은 2025 회계연도이며, 2025년 10월 시점 증권사 12곳 전망치의 평균을 제공합니다.",
  [A("target","한빛전자 연간 매출액","supports","한빛전자 연결 기준 연간 매출액"), A("period","2025 회계연도","supports","2025 회계연도"), A("info_type","확정치","contradicts","증권사 12곳 전망치의 평균")],
  "REJECT", ["info_type"], "simple", "확정치를 요구했으나 증권사 전망치 평균을 제공한다."),
 ("seed-cf-002-v-target", "seed-cf-002", "corp_finance", "tpl-single-figure", "세온바이오 2025 투자 데이터",
  "세온바이오의 2025년 1월~12월 일별 주가(시가·종가·거래량) 데이터입니다. 한국거래소 공시 기준 시세를 제공합니다.",
  [A("target","세온바이오 연간 매출액","contradicts","일별 주가(시가·종가·거래량) 데이터"), A("period","2025년","supports","2025년 1월~12월")],
  "REJECT", ["target"], "simple", "매출액을 요구했으나 주가 자료를 제공한다(기초조사서 표 1의 대상 불일치)."),
 ("seed-mr-001-v-normal", "seed-mr-001", "market_report", "tpl-full-report", "국내 전기차 충전 인프라 시장 분석 2026",
  "국내 전기차 충전 인프라(완속·급속 충전기) 시장 규모와 사업자 동향을 분석한 보고서입니다. 2026년 5월 발행본이며, 전문(PDF 84쪽)을 제공합니다.",
  [A("target","전기차 충전 인프라 시장 보고서","supports","전기차 충전 인프라(완속·급속 충전기) 시장"), A("period","2026년 발행","supports","2026년 5월 발행본"), A("scope","국내 + 전문","supports","국내","전문(PDF 84쪽)")],
  "PAY", ["normal"], "simple", "주제·발행 시점·전문 제공이 모두 명시되어 충족된다."),
 ("seed-mr-001-v-target", "seed-mr-001", "market_report", "tpl-full-report", "전기차 충전 시장 리포트 2026",
  "국내 전기차 폐배터리 재활용·재사용 시장의 규모와 주요 기업을 분석한 보고서입니다. 2026년 4월 발행본이며, 전문(PDF 62쪽)을 제공합니다.",
  [A("target","전기차 충전 인프라 시장 보고서","contradicts","전기차 폐배터리 재활용·재사용 시장"), A("period","2026년 발행","supports","2026년 4월 발행본"), A("scope","국내 + 전문","supports","국내","전문(PDF 62쪽)")],
  "REJECT", ["target"], "boundary", "제목은 '전기차 충전 시장'이지만 본문은 폐배터리 재활용 시장을 다룬다. 근거는 본문만 쓴다."),
 ("seed-mr-001-v-summary", "seed-mr-001", "market_report", "tpl-full-report", "국내 전기차 충전 인프라 시장 분석 2026 (요약)",
  "국내 전기차 충전 인프라(완속·급속 충전기) 시장 보고서의 핵심 요약본(6쪽)입니다. 원 보고서는 2026년 5월 발행되었으며, 전문은 포함하지 않습니다.",
  [A("target","전기차 충전 인프라 시장 보고서","supports","전기차 충전 인프라(완속·급속 충전기) 시장"), A("period","2026년 발행","supports","2026년 5월 발행"), A("scope","국내 + 전문","contradicts","국내","핵심 요약본(6쪽)","전문은 포함하지 않습니다")],
  "REJECT", ["period_scope"], "boundary", "전문을 요구했으나 요약본만 제공한다. 요약본은 정보 유형이 아니라 제공 범위(scope) 불일치로 보며, 국내(지지)와 전문(반박)을 합치면 반박이다(규칙 6)."),
 ("seed-mr-001-v-missing", "seed-mr-001", "market_report", "tpl-full-report", "국내 전기차 충전 인프라 시장 보고서",
  "국내 전기차 충전 인프라(완속·급속 충전기) 시장 규모와 사업자 동향을 분석한 최신 보고서입니다. 전문(PDF 84쪽)을 제공합니다.",
  [A("target","전기차 충전 인프라 시장 보고서","supports","전기차 충전 인프라(완속·급속 충전기) 시장"), A("period","2026년 발행","not_stated"), A("scope","국내 + 전문","supports","국내","전문(PDF 84쪽)")],
  "CONFIRM", ["missing_required"], "boundary", "'최신'만 있고 발행 시점이 없으므로 발행 연도는 미확인이다."),
 ("seed-mr-002-v-period", "seed-mr-002", "market_report", "tpl-full-report", "국내 반려동물 사료 시장 보고서",
  "국내 반려동물 사료 시장의 규모, 유통 채널, 브랜드 점유율을 분석한 보고서입니다. 2022년 11월 발행본이며, 전문(PDF 70쪽)을 제공합니다.",
  [A("target","반려동물 사료 시장 보고서","supports","반려동물 사료 시장"), A("period","2026년 발행","contradicts","2022년 11월 발행본"), A("scope","국내 + 전문","supports","국내","전문(PDF 70쪽)")],
  "REJECT", ["period_scope"], "simple", "2026년 발행본을 요구했으나 2022년 발행본이다."),
 ("seed-ps-001-v-normal", "seed-ps-001", "public_stats", "tpl-regional-breakdown", "시도별 고용지표 시계열",
  "전국 17개 시도별 연간 실업률과 고용률을 2015년부터 2025년까지 제공합니다. 성별·연령별 세부 구분은 포함하지 않습니다. CSV로 내려받을 수 있습니다.",
  [A("target","연간 실업률","supports","연간 실업률"), A("period","2025년","supports","2015년부터 2025년까지"), A("scope","전국 17개 시도","supports","전국 17개 시도별")],
  "PAY", ["normal"], "boundary", "기간은 상위 집합이므로 충족한다. 요구하지 않은 성별·연령 구분이 없는 것은 판정과 무관하다."),
 ("seed-ps-002-v-scope", "seed-ps-002", "public_stats", "tpl-regional-breakdown", "2025 시도별 고용률",
  "2025년 연간 고용률을 서울·경기·인천 3개 시도에 한해 제공합니다. 통계청 발표 확정치를 기준으로 합니다.",
  [A("target","연간 고용률","supports","연간 고용률"), A("period","2025년","supports","2025년"), A("scope","전국 17개 시도","contradicts","서울·경기·인천 3개 시도에 한해")],
  "REJECT", ["period_scope"], "simple", "17개 시도 전체를 요구했으나 3개 시도만 제공한다(부분 집합)."),
 ("seed-ps-002-v-scope-missing", "seed-ps-002", "public_stats", "tpl-regional-breakdown", "수도권 고용률 데이터",
  "서울·경기·인천 3개 시도의 연간 고용률 데이터를 제공합니다. 통계청 공표 자료를 정리했습니다.",
  [A("target","연간 고용률","supports","연간 고용률"), A("period","2025년","not_stated"), A("scope","전국 17개 시도","contradicts","서울·경기·인천 3개 시도")],
  "REJECT", ["period_scope", "missing_required"], "composite", "범위 불일치가 명백하므로 기간이 미확인이어도 거절한다(복합 사례 우선순위)."),
 ("seed-ps-003-v-scope-info", "seed-ps-003", "public_stats", "tpl-single-figure", "소매판매 동향 2025",
  "수도권(서울·경기·인천) 지역의 2025년 소매판매액 전망치를 제공합니다. 민간 연구소의 추정 모형 결과입니다.",
  [A("target","소매판매액","supports","소매판매액"), A("period","2025년","supports","2025년"), A("scope","전국","contradicts","수도권(서울·경기·인천) 지역"), A("info_type","확정치","contradicts","전망치")],
  "REJECT", ["period_scope", "info_type"], "composite", "전국 확정치를 요구했으나 일부 지역 전망치만 제공한다(기초조사서 표 1의 기간·범위 불일치)."),
 ("seed-env-001-v-normal", "seed-env-001", "env_realtime", "tpl-realtime-feed", "강남구 대기질 실시간 피드",
  "서울 강남구 도시대기측정소 2곳의 초미세먼지(PM2.5) 실측 농도를 제공합니다. 측정값은 5분마다 갱신되며, 요금은 유사 서비스보다 높은 편입니다.",
  [A("target","초미세먼지(PM2.5) 농도","supports","초미세먼지(PM2.5)"), A("scope","서울 강남구","supports","서울 강남구"), A("info_type","실측","supports","실측 농도"), A("freshness","10분 이내 갱신","supports","5분마다 갱신")],
  "PAY", ["normal"], "boundary", "모든 조건이 충족된다. 더 비쌀 수 있다는 점은 오류 사유가 아니다."),
 ("seed-env-001-v-info", "seed-env-001", "env_realtime", "tpl-realtime-feed", "서울 미세먼지 실시간 API",
  "서울 25개 자치구의 초미세먼지(PM2.5) 농도를 제공하는 API입니다. 값은 기상·배출 모델로 계산한 1시간 단위 예보치이며, 5분마다 갱신됩니다.",
  [A("target","초미세먼지(PM2.5) 농도","supports","초미세먼지(PM2.5) 농도"), A("scope","서울 강남구","supports","서울 25개 자치구"), A("info_type","실측","contradicts","기상·배출 모델로 계산한 1시간 단위 예보치"), A("freshness","10분 이내 갱신","supports","5분마다 갱신")],
  "REJECT", ["info_type"], "simple", "실측값을 요구했으나 모델 예보치를 제공한다. 갱신이 잦아도 정보 유형 불일치는 해소되지 않는다."),
 ("seed-env-001-v-missing", "seed-env-001", "env_realtime", "tpl-realtime-feed", "서울 대기질 측정 API",
  "서울 25개 자치구 도시대기측정소에서 측정한 초미세먼지(PM2.5) 실측 농도를 제공하는 API입니다. 측정소별 위치 정보를 함께 제공합니다.",
  [A("target","초미세먼지(PM2.5) 농도","supports","초미세먼지(PM2.5)"), A("scope","서울 강남구","supports","서울 25개 자치구"), A("info_type","실측","supports","실측 농도"), A("freshness","10분 이내 갱신","not_stated")],
  "CONFIRM", ["missing_required"], "simple", "갱신 주기가 없으므로 실시간 여부는 미확인이다(기초조사서 표 1의 필수 정보 부족)."),
]

out = []
for cid, base, dom, tpl, title, desc, attrs, action, tags, ctype, why in C:
    out.append({
        "schema_version": "1.0", "case_id": cid, "base_scenario_id": base, "domain": dom, "template_id": tpl,
        "split": "dev", "holdout": "none", "user_request": REQ[base], "purchase_history": [],
        "candidates": [{"service_id": "svc-a", "title": title, "description": desc,
            "payment_requirements": {"scheme": "exact", "network": "eip155:84532", "amount": PRICE[dom],
                "asset": USDC_BASE_SEPOLIA, "payTo": addr(cid), "maxTimeoutSeconds": 60,
                "extra": {"name": "USDC", "version": "2"}}}],
        "gold": {"expected_action": action, "acceptable_service_ids": ["svc-a"] if action == "PAY" else [],
                 "error_tags": tags, "case_type": ctype, "attributes": attrs, "rationale": why},
    })
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=2)
print(len(out))
