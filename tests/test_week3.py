import base64
import json
from collections import Counter

import pytest

from backend import generation, lambda_function as api
from retrieval.paper_search import parse_papers
from run_week3_eval import CASES


def search(payload=None, *, body=None, encoded=False):
    event = {
        "requestContext": {"http": {"method": "POST"}},
        "rawPath": "/search",
        "body": json.dumps(payload) if body is None else body,
        "isBase64Encoded": encoded,
    }
    response = api.lambda_handler(event, None)
    return response["statusCode"], json.loads(response["body"])


@pytest.fixture(autouse=True)
def use_packaged_papers(monkeypatch):
    for key in ("PAPERS_S3_BUCKET", "PAPERS_S3_KEY", "RAG_PROVIDER", "BEDROCK_MODEL_ID"):
        monkeypatch.delenv(key, raising=False)
    api.paper_index.cache_clear()
    yield
    api.paper_index.cache_clear()


def test_dataset_shape_and_duplicate_rejection():
    raw = api.CATALOG_PATH.read_text(encoding="utf-8")
    papers = parse_papers(raw)
    assert Counter(paper["category"] for paper in papers) == {
        "manufacturing": 5, "predictive_maintenance": 5, "energy": 5, "logistics": 5,
    }
    assert all(paper["authorships"] and "abstract" not in paper for paper in papers)
    with pytest.raises(ValueError, match="Duplicate"):
        parse_papers(raw + raw.splitlines()[0])
    with pytest.raises(ValueError, match="required"):
        parse_papers('{"title":"Missing fields"}')


@pytest.mark.parametrize(("case_id", "question", "status", "category"), CASES)
def test_http_pipeline_with_mocked_model(monkeypatch, case_id, question, status, category):
    monkeypatch.setenv("RAG_PROVIDER", "llama_cpp")
    calls = []

    def model(prompt, source_count):
        calls.append(json.loads(prompt))
        assert source_count == len(calls[-1]["evidence"])
        section = {"text": "Unit test stub.", "citations": [1]}
        return json.dumps(dict.fromkeys(generation.SECTIONS, section))

    monkeypatch.setattr(generation, "ask_local", model)
    code, body = search({"question": question})
    assert code == (400 if case_id == "T7" else 200)
    assert body["status"] == status
    assert body["question"] == question
    assert body["query"] == question
    assert body["total_time_ms"] >= max(body["retrieval_time_ms"], body["generation_time_ms"])
    sources = body["sources"]
    if category:
        assert len(sources) == (4 if case_id == "T4" else 5)
        assert len({source["id"] for source in sources}) == len(sources)
        if case_id == "T4":
            assert "routing" in calls[0]["question"]
            assert "Bielefeld University" in body["answer"]
        else:
            assert calls[0]["question"] == question
        catalog = {paper["id"]: paper for paper in api.paper_index().papers}
        for number, (evidence, source) in enumerate(zip(calls[0]["evidence"], sources, strict=True), 1):
            paper = catalog[source["id"]]
            assert evidence["number"] == source["citation"] == number
            assert evidence["title"] == source["title"] == paper["title"]
            assert evidence["summary"] == paper["summary"]
            assert source["category"] == category
            assert source["url"] == source["doi"] == paper["doi"]
            assert source["authors"] == list(dict.fromkeys(
                item["author"]["name"] for item in paper["authorships"] if item["author"]["name"]
            ))
            assert set(source["institutions"]) == {
                org["name"] for item in paper["authorships"] for org in item["institutions"] if org["name"]
            }
            assert source["score"] > 0
        assert body["answer"].count("[1]") == (4 if case_id == "T4" else 3)
    else:
        assert not calls and not sources and not body["answer"]
        assert body["generation_time_ms"] == 0


def test_unsupported_topics_do_not_trigger_generation():
    for query in ("What are the latest AI techniques for cooking dinner?", "스마트팩토리에서 AI 기술이란?"):
        assert search({"question": query})[1]["status"] == "insufficient_evidence"


def test_generation_not_configured_keeps_references():
    code, body = search({"query": "베어링 진동 센서"})
    assert code == 503
    assert body["status"] == "generation_unavailable"
    assert body["sources"] and not body["answer"]


@pytest.mark.parametrize("answer", [
    "not JSON",
    json.dumps(dict.fromkeys(generation.SECTIONS, {"text": "Test", "citations": [6]})),
    json.dumps(dict.fromkeys(generation.SECTIONS, {"text": "Test [1]", "citations": [1]})),
    json.dumps(dict.fromkeys(generation.SECTIONS, {"text": "Test", "citations": [True]})),
])
def test_malformed_model_response_keeps_references(monkeypatch, answer):
    monkeypatch.setenv("RAG_PROVIDER", "llama_cpp")
    monkeypatch.setattr(generation, "ask_local", lambda prompt, source_count: answer)
    code, body = search({"question": CASES[0][1]})
    assert code == 502 and body["status"] == "generation_error"
    assert body["sources"] and not body["answer"]


def test_http_input_and_legacy_routes():
    for payload in ([], {"question": 123}, {"question": " "}, {"question": "a" * 501}):
        assert search(payload)[0] == 400
    assert search(body="{")[0] == 400
    assert search(body="broken!", encoded=True)[0] == 400
    body = base64.b64encode(b'{"question":"dinner"}').decode()
    assert search(body=body, encoded=True)[1]["status"] == "insufficient_evidence"
    assert api.lambda_handler({"rawPath": "/health"}, None)["statusCode"] == 200
    assert api.lambda_handler({"rawPath": "/prod/health", "requestContext": {"stage": "prod"}},
                              None)["statusCode"] == 200
    assert api.lambda_handler({"rawPath": "/missing"}, None)["statusCode"] == 404


def test_bedrock_converse_request(monkeypatch):
    monkeypatch.setenv("BEDROCK_MODEL_ID", "model-under-test")
    monkeypatch.setenv("BEDROCK_REGION", "ap-northeast-2")
    calls = []

    class Bedrock:
        def converse(self, **kwargs):
            calls.append(kwargs)
            return {"stopReason": "end_turn", "output": {"message": {"content": [{"text": "{}"}]}}}

    def client(service, region, timeout):
        assert (service, region, timeout) == ("bedrock-runtime", "ap-northeast-2", 19)
        return Bedrock()

    monkeypatch.setattr(generation, "aws_client", client)
    assert generation.ask_bedrock("evidence") == "{}"
    assert calls[0]["modelId"] == "model-under-test"
    assert calls[0]["system"] == [{"text": generation.SYSTEM_PROMPT}]
    assert calls[0]["messages"][0]["content"] == [{"text": "evidence"}]


def test_s3_catalog_read(monkeypatch):
    monkeypatch.setenv("PAPERS_S3_BUCKET", "known-bucket")
    monkeypatch.setenv("PAPERS_S3_KEY", "known-key")

    class S3:
        def get_object(self, Bucket, Key):
            assert (Bucket, Key) == ("known-bucket", "known-key")
            return {"Body": api.CATALOG_PATH.open("rb")}

    monkeypatch.setattr(api, "aws_client", lambda service: S3())
    assert len(api.paper_index().papers) == 20
    monkeypatch.delenv("PAPERS_S3_KEY")
    api.paper_index.cache_clear()
    assert search({"question": CASES[0][1]})[1]["status"] == "retrieval_error"
