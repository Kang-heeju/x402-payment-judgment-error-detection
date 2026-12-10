# x402 자율 결제의 판단 오류 탐지 실험

졸업논문 "AI Agent의 x402 기반 자율 결제에서 판단 오류 탐지 및 자기진단 방법 연구"의 코드·데이터·문서 저장소다. 결제 조건은 모두 유효하지만 사용자 목적에 맞지 않는 구매를, 결제 승인 직전에 검사기로 얼마나 막을 수 있는지 본다.

현재 진행 상황과 남은 일은 [`PROGRESS.md`](PROGRESS.md)에 있다.

## 구성

| 경로 | 내용 |
|------|------|
| `docs/protocol.md` | 실험 프로토콜: 분할·동결 규칙, 비교 설계, 지표, 모델 설정 |
| `docs/labeling-guide.md` | 정답 기준: 속성별 판정과 기대 행동 유도 규칙 |
| `docs/test-rules.md` | test 생성·표집 규칙 |
| `docs/b3-rules.md` | 비교군 B3(추출 + 규칙 대조)의 지원 범위 |
| `data/seed`, `data/dev` | dev 사례(시드 15개, 예비 50개)와 검수 기록 `REVIEW.md`(시드는 사람 검수, 예비는 언어모델 블라인드 재판정) |
| `specs/` | 기본 시나리오 명세(사례 생성기의 입력) |
| `src/x402/` | 모의 x402 환경: 메시지 형식, 지갑, 원장, 정산자, 리소스 서버, 공통 안전장치 |
| `src/agent/` | 최초 판단(B0), 검사기 B1·B2(`checkers.py`), B3(`b3.py`), 제안 방법 P와 ablation(`proposed.py`), 모델 클라이언트 |
| `src/runner/` | 실행기와 실행 기록 형식 |
| `src/eval/` | 채점(`report.py`), 실패 분석(`analysis.py`), 예산표(`budget.py`) |
| `src/dataset/` | 사례 검증, 사례 생성, 오프셋 계산, 재라벨링 도구 |
| `results/` | 실행 기록과 채점 결과 |
| `reports/`, `paper/` | 주간 보고, 보고서 생성 스크립트와 제출 문서 |

## 준비

- Python 3.9 이상. 실험 코드(`src/`)는 표준 라이브러리만 쓴다. 그림 생성(`reports/figures/`)에는 `matplotlib`이 필요하다.
- 실제 모델 호출에는 OpenRouter API 키가 필요하다. 저장소 루트 `.env`에 `OPENROUTER_API_KEY=...`를 넣는다(값이 `op://`로 시작하면 1Password CLI로 읽는다). 모델·업체·생성 설정은 `config/models.json`에 고정되어 있다.

## 재현 절차

```bash
# 1. 테스트와 데이터 검증
python3 -m unittest discover -s tests -t .
python3 -m src.dataset.validate data

# 2. 모델 없이 전체 경로 점검 (7개 방법, 고정 응답)
python3 -m src.runner.cli --cases data/seed --methods B0 B1 B2 B3 P P-sep P-evid --dry-run PAY --out /tmp/dry.jsonl

# 3. 최초 판단(B0) 실행: 사례 × 회차마다 한 번 만든다
python3 -m src.runner.cli --cases data/dev --methods B0 --seeds 0 1 2 --model main --out results/runs/dev_b0.jsonl

# 4. 검사기 방법: 같은 B0 기록의 최초 판단을 다시 쓴다 (protocol.md 6.1)
python3 -m src.runner.cli --cases data/dev --methods B1 B2 B3 P P-sep P-evid --seeds 0 1 2 --model main \
    --initial-from results/runs/dev_b0.jsonl --out results/runs/dev_checkers.jsonl

# 5. 채점: 지표, 혼동행렬, 기본 시나리오 단위 부트스트랩, 방법 간 차이 신뢰구간
python3 -m src.eval.report --cases data --runs results/runs/dev_b0.jsonl results/runs/dev_checkers.jsonl \
    --out results/eval/dev --pair P B1 --pair P B2 --pair P B3 --pair P P-sep --pair P P-evid

# 6. 실패 분석: 오류 유형, 속성 수준 일치, 인용 통계
python3 -m src.eval.analysis --cases data --runs results/runs/dev_b0.jsonl results/runs/dev_checkers.jsonl \
    --out results/eval/dev

# 7. 예산표: 실측 실행 기록으로 본 실험 비용·시간 추정
python3 -m src.eval.budget --runs results/runs/dev_b0.jsonl --price-in 0.15 --price-out 1.875 --n 152 --seeds 3
```

- 실행기는 `data` 전체가 검증을 통과하고, 실행할 사례가 모두 `REVIEW.md`에서 검수된 경우에만 실행한다(드라이런 제외).
- 실행 기록 옆에 `<이름>.meta.json`이 남는다: 모델·업체·정밀도, 생성 설정, 프롬프트 해시, 커밋, 실행 시각.
- API로 호출하므로 같은 시드라도 출력이 같다는 보장이 없다. 재현 범위는 "같은 업체·같은 정밀도·같은 실행 기간"이다(`docs/protocol.md` 8절).

## 확장 실험 (v2, 본 실험 동결 뒤)

본 실험의 방법·데이터·결과는 그대로 두고, 그 약점(바닥 효과, 검사기 개선이 정책 문구로 설명됨, P의 정상 구매 차단)을 보려고 추가한 실험이다. 사전 지정은 [`docs/protocol-v2.md`](docs/protocol-v2.md), 문헌 근거는 [`docs/related-work-v2.md`](docs/related-work-v2.md), 결과 요약은 [`reports/weekly/2026-12-03.md`](reports/weekly/2026-12-03.md).

| 경로 | 내용 |
|------|------|
| `docs/v2-authoring.md` | 어려운 사례 작성 규칙(기본 시나리오 하나 → 변형 7개) |
| `specs/v2/`, `data_v2/` | v2 명세와 생성된 사례(dev 42개, test 210개), 검수 기록 `REVIEW.md`(언어모델 블라인드 재판정. 연구자 검수는 실험 뒤인 12월 10일에 추가) |
| `src/dataset/generate_v2.py` | v2 생성기와 작성 감사(`--audit`) |
| `src/dataset/human_review.py` | v2 사례의 사람 검수 화면. `python3 -m src.dataset.human_review serve`로 켜고 <http://127.0.0.1:8811/>에서 검수한다. 기록은 `results/label_review_v2/human_review.json` |
| `src/agent/proposed_v2.py` | P2: 요구별 근거 검색 + 인용 확인 |
| `src/runner/v2.py` | v2 실행기: `B0`, `B0-pol`, 그리고 `B0-pol`의 판단 위에 얹는 `pol+B2`·`pol+P`·`pol+P2`·`pol+P2-sep`·`pol+P2-evid` |
| `src/eval/v2_analysis.py`, `src/eval/v2_models.py` | 묶음 부트스트랩, 부호 순열 검정, Holm 보정, 손익 분기, 에이전트 모델 비교 |
| `results/eval/v1_reanalysis`, `results/eval/v2_*` | 본 실험 자료 재분석, v2 결과 |
| `data_v2/test_b/` | 복제 세트 test-B 210개(동결). 실행 결과는 `results/eval/v2_testb_main`, 두 세트를 합친 보조 분석은 `v2_testab_main`, P2의 ablation은 `v2_test_ablation`·`v2_testb_ablation`·`v2_testab_ablation`, 본 실험 test에서의 세 검사기는 `v2_v1test_chk` |
| `reports/kcc/content_final_v2.py` | 최종 보고서 + 확장 실험 판의 원고. 11/29 최종본(`content_final.py`)은 그대로 두고 2.4절·7절·참고문헌을 더한다 |
| `reports/figures/make_v2_figure.py` | 확장 실험 그림(그림 3) |

```bash
# 사례 생성과 검증
python3 -m src.dataset.generate_v2 specs/v2/test/*.json --split test --audit \
    -o data_v2/test/cases.json --manifest specs/v2/generation/test_manifest.json
python3 -m src.dataset.validate data data_v2

# 기반 조건, 그 판단 위의 검사기 (상한은 docs/budget.md)
python3 -m src.runner.v2 --cases data_v2/test --methods B0 B0-pol --seeds 0 1 --model main \
    --max-cost-usd 1.36 --out results/runs/v2_test_base_main.jsonl
python3 -m src.runner.v2 --cases data_v2/test --methods pol+B2 pol+P2 pol+P --seeds 0 1 --model main \
    --initial-from results/runs/v2_test_base_main.jsonl --max-cost-usd 2.25 --out results/runs/v2_test_chk_main.jsonl

# 작은 에이전트의 판단 위에 주 모델 검사기
python3 -m src.runner.v2 --cases data_v2/test --methods pol+B2 pol+P2 --seeds 0 --model main --initial-model granite8 \
    --initial-from results/runs/v2_test_base_granite8.jsonl --out results/runs/v2_test_chk_granite8_main.jsonl

# 금액 민감도: 본 실험 test의 금액만 바꾼다
python3 -m src.runner.v2 --cases data/test --methods B0 --seeds 0 --only-expected CONFIRM --price-usdc 500 \
    --out results/runs/v2_price_b0_500usdc.jsonl

# 분석
python3 -m src.eval.v2_analysis --cases data_v2/test --runs results/runs/v2_test_base_main.jsonl results/runs/v2_test_chk_main.jsonl \
    --manifest specs/v2/generation/test_manifest.json --pair pol+P2 B0-pol --primary pol+P2 B0-pol wrong_payment \
    --out results/eval/v2_test_main

# 에이전트 모델 비교, 사람 검수 라벨(본 실험 test)에서의 P2, 그림과 확장판 보고서
python3 -m src.eval.v2_models --cases data_v2/test --reference main --model main=results/runs/v2_test_base_main.jsonl \
    --model granite8=results/runs/v2_test_base_granite8.jsonl --manifest specs/v2/generation/test_manifest.json \
    --out results/eval/v2_test_models
python3 -m src.runner.v2 --cases data/test --methods pol+P2 --seeds 0 1 2 --model main \
    --initial-from results/runs/test_b0pol_main.jsonl --out results/runs/v2_v1test_p2_main.jsonl
uv run --with matplotlib python reports/figures/make_v2_figure.py results/eval/v2_test_main/v2_analysis.json \
    -o reports/figures/fig3_v2_main.png
python3 reports/kcc/build_docx.py reports/kcc/content_final_v2.py -o "paper/grad_final.docx"
```

- 실행이 중간에 멈추면 기록은 `<out>.partial`에 남고 `--resume`으로 이어서 실행한다. 업체의 요청 제한으로 실패한 실행만 다시 돌리려면 `--resume --retry-transport-fails`.
- OpenRouter는 동시 요청마다 잔액을 선점한다(이 실험에서 요청당 약 $0.13~0.16). 잔액이 적으면 `--workers`를 줄인다.

## 사례 만들기

```bash
python3 -m src.dataset.generate specs/test/*.json --split test -o data/test/cases.json \
    --manifest specs/test/generation/manifest.json
```

명세 작성 방법은 [`specs/README.md`](specs/README.md)에 있다.
