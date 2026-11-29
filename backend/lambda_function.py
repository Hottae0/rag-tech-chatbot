"""TechBridge HTTP API for API Gateway payload format 2.0."""

import base64
import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from time import perf_counter

from backend.generation import GenerationError, GenerationUnavailable, aws_client, generate_answer
from retrieval.bm25_search import BM25Search
from retrieval.paper_search import METADATA_QUERY, parse_papers, search_papers

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data/papers.jsonl"
MAX_CATALOG_BYTES = 512 * 1024
MAX_BODY_BYTES = 16 * 1024
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)


def make_response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"},
        "body": json.dumps(body, ensure_ascii=False),
    }


@lru_cache(maxsize=1)
def paper_index():
    bucket = os.getenv("PAPERS_S3_BUCKET", "").strip()
    key = os.getenv("PAPERS_S3_KEY", "").strip()
    if bool(bucket) != bool(key):
        raise ValueError("PAPERS_S3_BUCKET and PAPERS_S3_KEY must be set together")
    if bucket:
        client = aws_client("s3")
        response = client.get_object(Bucket=bucket, Key=key)
        with response["Body"] as stream:
            data = stream.read(MAX_CATALOG_BYTES + 1)
    else:
        with CATALOG_PATH.open("rb") as stream:
            data = stream.read(MAX_CATALOG_BYTES + 1)
    if len(data) > MAX_CATALOG_BYTES:
        raise ValueError("Paper catalog exceeds the configured size limit")
    return BM25Search(parse_papers(data.decode("utf-8")))


def source_for(hit, citation):
    paper = hit["paper"]
    authors = list(dict.fromkeys(
        record["author"]["name"] for record in paper["authorships"] if record["author"]["name"]
    ))
    institutions = list(dict.fromkeys(
        institution["name"] for record in paper["authorships"]
        for institution in record["institutions"] if institution["name"]
    ))
    return {
        "citation": citation, "id": paper["id"], "title": paper["title"],
        "year": paper["publication_year"], "authors": authors, "institutions": institutions,
        "url": paper["landing_page_url"], "doi": paper["doi"], "score": round(hit["score"], 6),
        "category": paper["category"], "keywords": hit["matched_terms"],
    }


def elapsed_ms(start):
    return round((perf_counter() - start) * 1000, 3)


def search_response(event):
    started = perf_counter()
    result = {
        "query": "", "question": "", "answer": "", "sources": [],
        "retrieval_time_ms": 0, "generation_time_ms": 0, "total_time_ms": 0,
    }

    def finish(status, code=200, message=""):
        result.update(status=status, total_time_ms=elapsed_ms(started))
        if message:
            result["message"] = message
            if code >= 400:
                result["error"] = message
        LOGGER.info("search status=%s sources=%d retrieval_ms=%.3f generation_ms=%.3f total_ms=%.3f",
                    status, len(result["sources"]), result["retrieval_time_ms"],
                    result["generation_time_ms"], result["total_time_ms"])
        return make_response(code, result)

    try:
        body = event.get("body") or "{}"
        if len(body) > MAX_BODY_BYTES:
            return finish("invalid_request", 413, "Request body is too large")
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body, validate=True).decode("utf-8")
        body = json.loads(body)
    except (ValueError, TypeError):
        return finish("invalid_request", 400, "Invalid JSON body")
    if not isinstance(body, dict):
        return finish("invalid_request", 400, "JSON object is required")
    question = body.get("question", body.get("query", ""))
    if not isinstance(question, str) or not question.strip():
        return finish("invalid_request", 400, "Question is required")
    if len(question) > 500:
        return finish("invalid_request", 400, "Question is too long")
    query = question.strip()
    result.update(query=query, question=question)
    asks_about_researchers = bool(METADATA_QUERY.search(query))

    started_retrieval = perf_counter()
    try:
        hits = search_papers(paper_index(), query)
    except Exception as exc:
        LOGGER.error("Paper retrieval failed: %s", type(exc).__name__)
        result["retrieval_time_ms"] = elapsed_ms(started_retrieval)
        return finish("retrieval_error", 503, "논문 데이터에 연결할 수 없습니다.")
    result["retrieval_time_ms"] = elapsed_ms(started_retrieval)
    if not hits:
        if asks_about_researchers:
            return finish("needs_clarification", message="연구자나 연구기관을 찾으려면 기술 주제를 함께 입력해 주세요.")
        return finish("insufficient_evidence", message="질문에 관련된 논문을 찾지 못했습니다.")

    sources = [source_for(hit, citation) for citation, hit in enumerate(hits, 1)]
    result["sources"] = sources
    evidence = [
        {"number": source["citation"], "title": source["title"], "year": source["year"],
         "summary": hit["paper"]["summary"]}
        for source, hit in zip(sources, hits)
    ]
    generation_query = query
    if asks_about_researchers:
        keywords = ", ".join(dict.fromkeys(word for source in sources for word in source["keywords"]))
        english = not re.search(r"[가-힣]", query)
        generation_query = (
            f"Explain the methods in the evidence for this topic: {keywords}." if english
            else f"기술 주제({keywords})에 관한 방법과 적용 사례를 논문 근거로 한국어로 설명해 주세요."
        )
    started_generation = perf_counter()
    try:
        result["answer"] = generate_answer(generation_query, evidence)
    except (GenerationUnavailable, GenerationError) as exc:
        LOGGER.warning("Answer generation failed: %s", exc)
        result["generation_time_ms"] = elapsed_ms(started_generation)
        if isinstance(exc, GenerationUnavailable):
            return finish("generation_unavailable", 503, "답변 모델을 사용할 수 없습니다. 검색된 논문을 확인할 수 있습니다.")
        return finish("generation_error", 502, "근거를 갖춘 답변을 생성하지 못했습니다. 검색된 논문을 확인할 수 있습니다.")
    result["generation_time_ms"] = elapsed_ms(started_generation)
    if asks_about_researchers:
        affiliations = [
            f"{', '.join(source['institutions'])} [{source['citation']}]"
            for source in sources if source["institutions"]
        ]
        label = "Affiliations at publication" if english else "논문 발표 당시 소속기관"
        if affiliations:
            result["answer"] += "\n\n" + "\n".join((label, *affiliations))
    return finish("ok")


def lambda_handler(event, context):
    request_context = event.get("requestContext", {})
    http = request_context.get("http", {})
    method = http.get("method", "GET")
    path = event.get("rawPath", "/")
    stage = request_context.get("stage")
    if stage and stage != "$default" and path.startswith(f"/{stage}/"):
        path = path[len(stage) + 1:]
    if method == "GET" and path == "/health":
        return make_response(200, {
            "status": "ok", "service": "rag-tech-chatbot", "message": "TechBridge API is running",
        })
    if method == "POST" and path == "/search":
        return search_response(event)
    return make_response(404, {"error": "Route not found"})
