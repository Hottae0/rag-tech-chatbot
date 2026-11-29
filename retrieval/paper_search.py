"""Search the fixed industrial catalog in Korean or English."""

import json
import re

from retrieval.bm25_search import BM25Search, tokenize

# Distinctive terms gate retrieval. General words such as "AI", "research",
# "factory", and "optimization" can help rank hits but cannot admit a paper.
TOPIC_TERMS = {
    "manufacturing": frozenset(
        "defect anomaly inspection vision mvtec padim patchcore draem visa scratch surface".split()
    ),
    "predictive_maintenance": frozenset(
        "failure fault prognostics diagnostic maintenance sensor vibration bearing turbofan rul degradation".split()
    ),
    "energy": frozenset(
        "energy electricity power consumption carbon emissions rolling".split()
    ),
    "logistics": frozenset(
        "logistics routing route delivery inventory supply warehouse vehicle vrp cvrp".split()
    ),
}
KOREAN_TERMS = {
    "불량": "defect anomaly inspection", "결함": "defect anomaly",
    "이상 탐지": "anomaly detection", "이상 감지": "anomaly detection",
    "품질 검사": "visual inspection defect", "외관 검사": "visual inspection defect",
    "비전": "vision", "표면 검사": "surface defect inspection", "스크래치": "scratch defect",
    "스마트팩토리": "smart factory", "스마트 팩토리": "smart factory",
    "제조업": "manufacturing", "제조 공정": "manufacturing process",
    "설비": "equipment", "고장": "failure fault prognostics", "예지": "predictive maintenance prognostics",
    "유지보수": "maintenance", "센서": "sensor", "진동": "vibration",
    "베어링": "bearing", "잔여 수명": "remaining useful life rul", "잔존 수명": "remaining useful life rul",
    "상태 감시": "condition monitoring sensor", "상태 모니터링": "condition monitoring sensor",
    "에너지": "energy", "전력": "electricity power", "소비": "consumption",
    "절감": "efficiency", "탄소": "carbon emissions", "열간 압연": "hot strip rolling",
    "스케줄링": "scheduling", "생산 일정": "production scheduling", "최적화": "optimization",
    "물류": "logistics", "경로": "routing route", "배송": "delivery routing",
    "배차": "vehicle routing", "차량": "vehicle", "재고": "inventory",
    "공급망": "supply chain", "공급 사슬": "supply chain", "창고": "warehouse",
}
ENGLISH_FORMS = {
    "anomalies": "anomaly", "defects": "defect", "diagnostics": "diagnostic",
    "faults": "fault", "failures": "failure", "sensors": "sensor", "bearings": "bearing",
    "routes": "route", "vehicles": "vehicle", "deliveries": "delivery",
    "inventories": "inventory", "optimisation": "optimization",
}
METADATA_QUERY = re.compile(r"연구자|연구기관|연구 기관|대학|\b(authors?|researchers?|institutions?|universit(?:y|ies))\b", re.I)
WORK_ID = re.compile(r"https://openalex\.org/W[1-9]\d*")
DOI_URL = re.compile(r"https://doi\.org/10\.\d{4,}/[^\s<>\\]+", re.I)
REQUIRED_PAPER_FIELDS = {
    "id", "title", "summary", "summary_source", "publication_year", "authorships",
    "keywords", "category", "doi", "source", "landing_page_url",
}


def parse_papers(data):
    papers = []
    ids, dois = set(), set()
    for line in data.splitlines():
        if not line.strip():
            continue
        paper = json.loads(line)
        if not isinstance(paper, dict) or not REQUIRED_PAPER_FIELDS.issubset(paper):
            raise ValueError("Paper is missing required fields")
        if (
            not all(isinstance(paper[key], str) and paper[key].strip()
                    for key in REQUIRED_PAPER_FIELDS - {"authorships", "keywords", "publication_year"})
            or not WORK_ID.fullmatch(paper["id"])
            or not DOI_URL.fullmatch(paper["doi"])
            or paper["source"] != paper["id"]
            or paper["summary_source"] != paper["doi"]
            or paper["landing_page_url"] != paper["doi"]
            or paper["category"] not in TOPIC_TERMS
            or type(paper["publication_year"]) is not int
            or not isinstance(paper["keywords"], list) or not paper["keywords"]
            or not all(isinstance(keyword, str) and keyword.strip() for keyword in paper["keywords"])
            or not isinstance(paper["authorships"], list)
        ):
            raise ValueError("Invalid paper record")
        for authorship in paper["authorships"]:
            if (
                not isinstance(authorship, dict)
                or not valid_entity(authorship.get("author"), "A")
                or not isinstance(authorship.get("institutions"), list)
                or not all(valid_entity(institution, "I") for institution in authorship["institutions"])
            ):
                raise ValueError("Invalid paper authorship")
        doi = paper["doi"].lower()
        if paper["id"] in ids or doi in dois:
            raise ValueError("Duplicate paper ID or DOI")
        ids.add(paper["id"])
        dois.add(doi)
        papers.append(paper)
    if not papers:
        raise ValueError("Paper catalog is empty")
    return papers


def valid_entity(entity, kind):
    return (
        isinstance(entity, dict)
        and isinstance(entity.get("id"), str)
        and re.fullmatch(r"https://openalex\.org/" + kind + r"[1-9]\d*", entity["id"])
        and isinstance(entity.get("name"), str)
    )


def search_papers(index, question, top_k=5):
    translated = [english for korean, english in KOREAN_TERMS.items() if korean in question]
    terms = tokenize(" ".join((question, *translated)))
    if "ai" in terms:
        terms.extend(("machine", "deep", "learning"))
    terms = list(dict.fromkeys(ENGLISH_FORMS.get(term, term) for term in terms))
    keywords = set(terms)
    if not any(keywords & anchors for anchors in TOPIC_TERMS.values()):
        return []
    hits = index.search_terms(terms, len(index.papers))
    return [
        hit for hit in hits
        if TOPIC_TERMS[hit["paper"]["category"]].intersection(hit["matched_terms"])
    ][:max(0, top_k)]
