"""Run Week 3's eight cases against an HTTP server with a real model."""

import argparse
import json
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

CASES = [
    ("T1", "제조업에서 불량품을 자동으로 탐지하는 AI 기술에는 무엇이 있나요?", "ok", "manufacturing"),
    ("T2", "공장 설비의 고장을 사전에 예측할 수 있는 기술을 알려주세요.", "ok", "predictive_maintenance"),
    ("T3", "제조업에서 에너지 소비를 줄일 수 있는 AI 기술은 무엇인가요?", "ok", "energy"),
    ("T4", "물류 경로를 최적화하는 기술과 관련 연구기관을 알려주세요.", "ok", "logistics"),
    ("T5", "관련 연구를 수행하는 대학과 연구자는 누구인가요?", "needs_clarification", None),
    ("T6", "오늘 저녁 메뉴를 추천해주세요.", "insufficient_evidence", None),
    ("T7", "", "invalid_request", None),
    ("T8", "What are the recent methods for industrial defect detection?", "ok", "manufacturing"),
]


def evaluate(base_url):
    for case_id, question, expected, category in CASES:
        request = Request(
            base_url.rstrip("/") + "/search",
            data=json.dumps({"question": question}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=100) as response:
                status_code, body = response.status, json.load(response)
        except HTTPError as error:
            with error:
                status_code, body = error.code, json.load(error)
        sources = body["sources"]
        citations = set(map(int, re.findall(r"\[(\d+)\]", body["answer"])))
        citation_match = bool(citations) and citations <= {source["citation"] for source in sources}
        passed = (
            body["status"] == expected
            and status_code == (400 if expected == "invalid_request" else 200)
            and (
                0 < len(sources) <= 5 and citation_match
                and len({source["id"] for source in sources}) == len(sources)
                and all(source["category"] == category for source in sources)
                and any(source["authors"] and source["institutions"] for source in sources)
                if category else not sources and not body["answer"] and body["generation_time_ms"] == 0
            )
        )
        yield {
            "case": case_id, "http_status": status_code, "passed": passed,
            "citations_valid": citation_match if category else None, **body,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    args = parser.parse_args()
    passed = True
    for result in evaluate(args.url):
        print(json.dumps(result, ensure_ascii=False), flush=True)
        passed = passed and result["passed"]
    sys.exit(not passed)
