"""기본 시나리오 단위 묶음(cluster) 부트스트랩 (docs/protocol.md 7절 집계).

- 재표집 단위는 base_scenario_id다. 묶음을 복원 추출하면 그 안의 변형 사례와 반복 회차가 함께 움직인다
  (반복 회차는 사례 점수 = 회차 평균으로 이미 접혀 있다).
- 재표집 1회마다 지표 = 뽑힌 묶음(중복 포함) 안에서 분모 범주에 속한 사례 점수의 평균.
  분모 사례가 하나도 뽑히지 않으면 그 재표집은 N/A로 빼고 n_valid에 반영한다.
- 짝 차이(기본 P−B1, P−B2, P−B3)는 **같은 재표집 표본**에서 두 방법 값의 차이로 계산한다.
- 신뢰구간은 백분위수 구간(기본 95%), RNG는 random.Random(seed)로 고정한다.
"""

from __future__ import annotations

import random
from collections import Counter
from operator import mul
from typing import Mapping, Optional, Sequence

from src.eval.metrics import percentile

DEFAULT_PAIRS = (("P", "B1"), ("P", "B2"), ("P", "B3"))
DEFAULT_N_BOOT = 10000


def pair_label(a: str, b: str) -> str:
    """짝 차이 이름. 방법 ID에 '-'가 들어가므로(P-sep) 공백으로 구분한다."""
    return f"{a} - {b}"


def draw_cluster_weights(cluster_ids: Sequence[str], rng: random.Random) -> list:
    """묶음 수만큼 복원 추출해 cluster_ids 순서대로 뽑힌 횟수를 돌려준다."""
    drawn = Counter(rng.choices(cluster_ids, k=len(cluster_ids)))
    return [drawn[c] for c in cluster_ids]


def resample_cases(cluster_members: Mapping[str, Sequence[str]], rng: random.Random) -> list:
    """재표집 1회의 사례 목록 (묶음째 복제). 확인·디버깅용."""
    cluster_ids = sorted(cluster_members)
    weights = draw_cluster_weights(cluster_ids, rng)
    return [case for cid, w in zip(cluster_ids, weights) for _ in range(w) for case in cluster_members[cid]]


def _cluster_vectors(scores: Mapping[str, float], cluster_of: Mapping[str, str],
                     cluster_ids: Sequence[str]) -> tuple:
    """묶음별 사례 점수 합과 사례 수 벡터."""
    position = {cid: i for i, cid in enumerate(cluster_ids)}
    sums, counts = [0.0] * len(cluster_ids), [0] * len(cluster_ids)
    for case_id, score in scores.items():
        if case_id not in cluster_of:
            raise ValueError(f"묶음 정보가 없는 case_id: {case_id}")
        i = position[cluster_of[case_id]]
        total, weight = score if isinstance(score, tuple) else (score, 1)   # (점수 합, 실행 수)면 실행 건수 비율
        sums[i] += total
        counts[i] += weight
    return sums, counts


def _weighted_mean(vectors: tuple, weights: Sequence[int]) -> Optional[float]:
    sums, counts = vectors
    n = sum(map(mul, weights, counts))
    return sum(map(mul, weights, sums)) / n if n else None


def _interval(point: Optional[float], samples: Sequence[Optional[float]], confidence: float) -> dict:
    valid = [v for v in samples if v is not None]
    tail = (1 - confidence) / 2 * 100
    return {"estimate": point, "low": percentile(valid, tail), "high": percentile(valid, 100 - tail),
            "n_valid": len(valid)}


def _diff(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or b is None else a - b


def _split_pairs(methods: Sequence[str], pairs: Sequence[Sequence[str]]) -> tuple:
    kept = [(a, b) for a, b in pairs if a in methods and b in methods]
    skipped = [pair_label(a, b) for a, b in pairs if (a, b) not in kept]
    return kept, skipped


def cluster_bootstrap(case_scores: Mapping[str, Mapping[str, Mapping[str, float]]],
                      case_cluster: Mapping[str, str], *, n_boot: int = DEFAULT_N_BOOT, seed: int = 0,
                      pairs: Sequence[Sequence[str]] = DEFAULT_PAIRS, confidence: float = 0.95) -> dict:
    """방법별 지표와 짝 차이의 백분위수 신뢰구간.

    case_scores: {method: {metric: {case_id: 사례 점수}}} (metrics.all_case_scores)
    case_cluster: {case_id: base_scenario_id} — 재표집 모집단은 여기 있는 모든 묶음이다.
    두 방법 중 하나라도 없는 짝은 skipped_pairs로 보고하고 계산하지 않는다.
    """
    if n_boot < 1:
        raise ValueError("n_boot는 1 이상")
    cluster_ids = sorted(set(case_cluster.values()))
    vectors = {(m, k): _cluster_vectors(s, case_cluster, cluster_ids)
               for m, by_metric in case_scores.items() for k, s in by_metric.items()}
    full = [1] * len(cluster_ids)
    points = {key: _weighted_mean(vec, full) for key, vec in vectors.items()}
    samples: dict = {key: [] for key in vectors}
    rng = random.Random(seed)
    for _ in range(n_boot):
        weights = draw_cluster_weights(cluster_ids, rng)
        for key, vec in vectors.items():
            samples[key].append(_weighted_mean(vec, weights))
    methods = {m: {k: _interval(points[(m, k)], samples[(m, k)], confidence) for k in by_metric}
               for m, by_metric in case_scores.items()}
    kept, skipped = _split_pairs(list(case_scores), pairs)
    pair_results = {}
    for a, b in kept:
        shared = [k for k in case_scores[a] if k in case_scores[b]]
        pair_results[pair_label(a, b)] = {
            k: _interval(_diff(points[(a, k)], points[(b, k)]),
                         list(map(_diff, samples[(a, k)], samples[(b, k)])), confidence)
            for k in shared}
    return {"n_boot": n_boot, "seed": seed, "confidence": confidence, "n_clusters": len(cluster_ids),
            "methods": methods, "pairs": pair_results, "skipped_pairs": skipped}
