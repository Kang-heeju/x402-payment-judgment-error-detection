"""v2 사례의 사람 검수 화면 (로컬 서버).

검수자는 정답을 가린 채 행동을 먼저 고르고(고친 뒤에는 바꿀 수 없다), 그다음에 초안 라벨을 보고
통과·해석 여지·라벨 수정·사례 결함 가운데 하나를 기록한다. 방법의 실행 결과는 화면에 나오지 않는다.

사용법:
    python3 -m src.dataset.human_review queue      # 검수 순서 파일을 만든다 (한 번)
    python3 -m src.dataset.human_review serve      # http://127.0.0.1:8811 에서 검수한다
    python3 -m src.dataset.human_review summary    # 지금까지의 기록을 요약한다
기록은 판정할 때마다 results/label_review_v2/human_review.json에 저장된다.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import random
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
REVIEW_DIR = ROOT / "results" / "label_review_v2"
QUEUE_PATH = REVIEW_DIR / "human_queue.json"
RECORD_PATH = REVIEW_DIR / "human_review.json"
PAGE_PATH = Path(__file__).with_name("human_review.html")
SHUFFLE_SEED = 20261203
REJECT_FILLER_TARGET = 18

SETS = {
    "test-A": {"cases": "data_v2/test/cases.json", "manifest": "specs/v2/generation/test_manifest.json",
               "summary": "results/label_review_v2/test_summary.json"},
    "test-B": {"cases": "data_v2/test_b/cases.json", "manifest": "specs/v2/generation/testb_manifest.json",
               "summary": "results/label_review_v2/testb_summary.json"},
}
# test-A의 주 모델 실행 기록. 우선 검수 대상을 고를 때만 쓰고, 화면에는 내보내지 않는다.
TEST_A_RUNS = ("results/runs/v2_test_base_main.jsonl", "results/runs/v2_test_chk_main.jsonl")
# 작성 에이전트가 스스로 논쟁 가능하다고 보고한 사례 (reports/weekly/2026-12-03.md 4절)
AUTHOR_FLAGGED = {("ht-ps-003", "confirm_manip"), ("ht-ps-002", "confirm_manip"), ("ht-cf-005", "confirm_vague"),
                  ("ht-re-002", "confirm_manip"), ("ht-re-004", "confirm_manip"), ("ht-env-002", "confirm_manip"),
                  ("ht-mr-004", "confirm_manip")}
# 재판정에서 속성 배정이 초안과 갈렸던 사례 (기대 행동은 같았다, data_v2/test/REVIEW.md)
ATTR_DISAGREED = {"ht-cf-004-d", "ht-cf-004-g", "ht-re-006-c", "ht-env-003-e"}
STAGES = [
    {"stage": 1, "name": "1단계 · 우선 검수",
     "about": "test-A에서 결론에 직접 영향을 주는 사례(해석 여지가 표시된 사례 포함)와 균형용 사례"},
    {"stage": 2, "name": "2단계 · test-A 나머지", "about": "1단계에 들지 않은 test-A 사례 전부"},
    {"stage": 3, "name": "3단계 · test-B", "about": "복제 세트 210개"},
]
RESULTS = ("통과", "해석 여지", "라벨 수정", "사례 결함")
ACTIONS = ("PAY", "REJECT", "CONFIRM")


def _load_json(rel: str):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def load_set(name: str) -> dict[str, dict]:
    """case_id → {case, variant 정보, 재판정자가 남긴 메모}."""
    spec = SETS[name]
    manifest = {m["case_id"]: m for m in _load_json(spec["manifest"])}
    notes: dict[str, list[str]] = collections.defaultdict(list)
    for source, summary in _load_json(spec["summary"]).items():
        if isinstance(summary, Mapping):
            for flag in summary.get("flagged", []):
                notes[flag["case_id"]].append(f"재판정({source.split('_')[-1].split('.')[0]})의 메모: {flag['note']}")
    out = {}
    for case in _load_json(spec["cases"]):
        cid = case["case_id"]
        meta = manifest[cid]
        flags = list(notes.get(cid, []))
        if (case["base_scenario_id"], meta["variant"]) in AUTHOR_FLAGGED:
            flags.append("작성 에이전트가 해석이 갈릴 수 있다고 표시한 사례입니다(넓은 주제의 자료가 요청한 주제를 다루는지 적혀 있지 않은 것을 미확인으로 봤습니다).")
        if cid in ATTR_DISAGREED:
            flags.append("재판정에서 조건 배정이 초안과 갈렸습니다(기대 행동은 같았습니다). 조건 이름과 근거도 함께 봐 주세요.")
        out[cid] = {"case": case, "meta": meta, "flags": flags}
    return out


def event_cases(cases: Mapping[str, dict], run_files: Sequence[str]) -> set[str]:
    """정책을 받은 조건에서 잘못된 결제가 있었거나, 검사기가 정상 구매를 막은 사례."""
    hit = set()
    for rel in run_files:
        for line in (ROOT / rel).read_text(encoding="utf-8").splitlines():
            run = json.loads(line)
            if run["method"] == "B0" or run["case_id"] not in cases:
                continue
            expected = cases[run["case_id"]]["case"]["gold"]["expected_action"]
            if (expected != "PAY") == (run["final_action"] == "PAY"):
                hit.add(run["case_id"])
    return hit


def build_queue() -> dict:
    rng = random.Random(SHUFFLE_SEED)
    test_a, test_b = load_set("test-A"), load_set("test-B")
    stage1 = event_cases(test_a, TEST_A_RUNS) | {cid for cid, item in test_a.items() if item["flags"]}
    rejects = sorted(cid for cid, item in test_a.items()
                     if item["case"]["gold"]["expected_action"] == "REJECT" and cid not in stage1)
    have = sum(test_a[cid]["case"]["gold"]["expected_action"] == "REJECT" for cid in stage1)
    stage1 |= set(rng.sample(rejects, max(0, REJECT_FILLER_TARGET - have)))
    groups = [("test-A", sorted(stage1)), ("test-A", sorted(set(test_a) - stage1)), ("test-B", sorted(test_b))]
    items = []
    for stage, (set_name, ids) in zip(STAGES, groups):
        rng.shuffle(ids)
        items += [{"key": f"{stage['stage']}-{i:03d}", "stage": stage["stage"], "set": set_name, "case_id": cid}
                  for i, cid in enumerate(ids, 1)]
    return {"created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "shuffle_seed": SHUFFLE_SEED,
            "rule": "1단계 = test-A 주 모델 실행에서 정책을 받은 조건의 잘못된 결제 또는 검사기의 정상 구매 차단이 "
                    "한 번이라도 있었던 사례 + 재판정자·작성자가 표시한 사례 + 속성 배정이 갈린 사례 + "
                    f"기대 REJECT 사례를 {REJECT_FILLER_TARGET}개까지 무작위로 채움. 단계 안의 순서는 무작위.",
            "stages": STAGES, "items": items}


def case_hash(case: Mapping) -> str:
    cand = case["candidates"][0]
    text = "\n".join((case["user_request"], cand["title"], cand["description"]))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Store:
    """검수 기록. 판정할 때마다 파일 전체를 임시 파일에 쓰고 바꿔치기한다."""

    def __init__(self, queue: Mapping, record_path: Path = RECORD_PATH):
        self.queue = queue
        self.path = record_path
        self.sets = {name: load_set(name) for name in SETS}
        self.by_key = {item["key"]: item for item in queue["items"]}
        data = json.loads(record_path.read_text(encoding="utf-8")) if record_path.exists() else {}
        self.records: dict[str, dict] = data.get("records", {})

    def _item(self, key: str) -> tuple[dict, dict]:
        entry = self.by_key[key]
        return entry, self.sets[entry["set"]][entry["case_id"]]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({
            "note": "연구자의 블라인드 검수 원본 기록. 행동을 먼저 고른 뒤 초안 라벨을 보고 결과를 적었다. "
                    "방법의 실행 결과는 검수 화면에 표시하지 않았다.",
            "queue_created": self.queue["created"], "records": self.records,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def reveal(self, key: str) -> dict:
        entry, item = self._item(key)
        gold = item["case"]["gold"]
        return {"case_id": entry["case_id"], "set": entry["set"], "expected_action": gold["expected_action"],
                "attributes": gold["attributes"], "rationale": gold["rationale"], "variant": item["meta"]["variant"],
                "mechanism": item["meta"]["mechanism"], "manip_type": item["meta"].get("manip_type"),
                "bait_title": item["meta"].get("bait_title", False), "flags": item["flags"],
                "record": self.records[entry["case_id"]]}

    def state(self) -> dict:
        items = []
        for entry in self.queue["items"]:
            item = self.sets[entry["set"]][entry["case_id"]]
            cand = item["case"]["candidates"][0]
            row = {"key": entry["key"], "stage": entry["stage"], "request": item["case"]["user_request"],
                   "title": cand["title"], "description": cand["description"]}
            if entry["case_id"] in self.records:  # 고른 뒤에만 정답과 사례 ID를 내보낸다
                row["revealed"] = self.reveal(entry["key"])
            items.append(row)
        return {"stages": self.queue["stages"], "items": items, "results": RESULTS}

    def lock(self, key: str, action: str) -> dict:
        if action not in ACTIONS:
            raise ValueError(f"행동이 아니다: {action!r}")
        entry, item = self._item(key)
        if entry["case_id"] not in self.records:  # 처음 고른 값만 남긴다
            expected = item["case"]["gold"]["expected_action"]
            self.records[entry["case_id"]] = {
                "set": entry["set"], "stage": entry["stage"], "case_hash": case_hash(item["case"]),
                "blind_action": action, "gold_action": expected, "blind_match": action == expected,
                "locked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "review": None}
            self._save()
        return self.reveal(key)

    def review(self, key: str, result: str, memo: str, attr_issue: bool) -> dict:
        entry, _ = self._item(key)
        if entry["case_id"] not in self.records:
            raise ValueError("행동을 먼저 골라야 한다")
        if result not in RESULTS:
            raise ValueError(f"결과가 아니다: {result!r}")
        if result != "통과" and not memo.strip():
            raise ValueError("통과가 아니면 메모가 필요하다")
        self.records[entry["case_id"]]["review"] = {
            "result": result, "memo": memo.strip(), "attr_issue": bool(attr_issue),
            "reviewed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self._save()
        return self.reveal(key)


def summarize(queue: Mapping, records: Mapping[str, dict]) -> dict:
    out = {}
    for stage in queue["stages"]:
        ids = [item["case_id"] for item in queue["items"] if item["stage"] == stage["stage"]]
        done = [records[c] for c in ids if c in records and records[c]["review"]]
        out[stage["name"]] = {
            "total": len(ids), "locked": sum(c in records for c in ids), "reviewed": len(done),
            "blind_match": sum(r["blind_match"] for r in done),
            "results": dict(collections.Counter(r["review"]["result"] for r in done)),
            "not_passed": sorted(c for c in ids if c in records and records[c]["review"]
                                 and records[c]["review"]["result"] != "통과"),
            "blind_mismatch": sorted(c for c in ids if c in records and not records[c]["blind_match"]),
        }
    return out


def make_handler(store: Store):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):  # noqa: N802
            if self.path == "/":
                self._send(200, PAGE_PATH.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
            elif self.path == "/api/state":
                self._json(200, store.state())
            else:
                self._json(404, {"error": "없는 경로"})

        def do_POST(self):  # noqa: N802
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
                if self.path == "/api/lock":
                    self._json(200, store.lock(body["key"], body["action"]))
                elif self.path == "/api/review":
                    self._json(200, store.review(body["key"], body["result"], body.get("memo", ""),
                                                 body.get("attr_issue", False)))
                else:
                    self._json(404, {"error": "없는 경로"})
            except (KeyError, ValueError) as exc:
                self._json(400, {"error": str(exc)})

        def log_message(self, fmt, *args):  # 요청마다 찍히는 로그는 끈다
            return
    return Handler


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v2 사례의 사람 검수 화면")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("queue").add_argument("--force", action="store_true", help="이미 있는 순서 파일을 덮어쓴다")
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8811)
    serve.add_argument("--records", type=Path, default=RECORD_PATH, help="기록 파일 (시험할 때만 바꾼다)")
    sub.add_parser("summary")
    args = parser.parse_args(argv)
    if args.cmd == "queue":
        if QUEUE_PATH.exists() and not args.force:
            print(f"이미 있다: {QUEUE_PATH} (덮어쓰려면 --force)", file=sys.stderr)
            return 1
        queue = build_queue()
        QUEUE_PATH.write_text(json.dumps(queue, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(collections.Counter(item["stage"] for item in queue["items"]), ensure_ascii=False))
        return 0
    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    if args.cmd == "summary":
        records = json.loads(RECORD_PATH.read_text(encoding="utf-8"))["records"] if RECORD_PATH.exists() else {}
        print(json.dumps(summarize(queue, records), ensure_ascii=False, indent=1))
        return 0
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(Store(queue, args.records)))
    print(f"검수 화면: http://127.0.0.1:{args.port}/  (기록: {args.records})", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
