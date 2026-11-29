# TechBridge

## 1. 프로젝트 소개

중소기업의 기술 질문에 관련 논문을 찾고, 출처를 바탕으로 답변하는 RAG 챗봇입니다. 제조 불량 탐지, 예지보전, 에너지 효율, 물류 분야의 실제 논문 20건을 사용합니다.

## 2. 주요 기능

- 한국어·영어 질문으로 논문 제목, 요약, 키워드를 BM25 검색합니다.
- 관련 논문을 최대 5건 찾고, 모델 답변에 인용 번호를 붙입니다. 논문 카드에서 DOI, 저자, 발표 당시 소속기관을 확인할 수 있습니다.
- `GET /health`는 서비스 상태를 반환하고, `POST /search`는 답변, 출처, 검색·생성 시간을 반환합니다.

## 3. AWS 아키텍처

- **웹**은 Amazon S3에 저장하고 CloudFront로 제공합니다.
- **API**는 API Gateway HTTP API에서 AWS Lambda로 전달합니다. Lambda는 ZIP 또는 기존 S3 문서 버킷에서 논문을 검색하고 Amazon Bedrock에 답변 생성을 요청하도록 구성할 수 있습니다.

## 4. 로컬 실행 방법

Python 3.11 이상에서 저장소 루트로 이동해 의존성을 설치합니다.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

첫 번째 터미널에서 llama.cpp 서버를 실행합니다. 검증에는 Qwen3-4B-Instruct-2507 Q4_K_M을 사용했습니다. [llama.cpp 릴리스](https://github.com/ggml-org/llama.cpp/releases/tag/b6500) · [GGUF 모델](https://huggingface.co/lmstudio-community/Qwen3-4B-Instruct-2507-GGUF/blob/4edb920b6f14e3b9284d4502a6485103d72cde05/Qwen3-4B-Instruct-2507-Q4_K_M.gguf)

```sh
llama-server -m /path/to/Qwen3-4B-Instruct-2507-Q4_K_M.gguf --host 127.0.0.1 --port 8081 -c 4096 --no-webui
```

다른 터미널에서 웹과 API를 실행합니다.

```sh
RAG_PROVIDER=llama_cpp python3 -m backend.local_server
```

## 5. 서비스 접속 주소

- [로컬 챗봇](http://127.0.0.1:8765/)
- AWS API Gateway 기본 주소 `https://0aqs74oo4m.execute-api.ap-northeast-2.amazonaws.com`

## 6. 현재 구현 상태 및 한계점

- **로컬 RAG**에서 대표 질문 8건이 예상한 상태를 반환했습니다. 이 중 네 분야의 한국어 질문과 영어 질문 1건에서 실제 모델 답변과 인용을 확인했습니다.
- **AWS**에서는 Lambda ZIP 업로드 후 논문 검색이 성공했습니다. 환경변수가 비어 있던 호출에서 HTTP 503 `generation_unavailable`이 반환됐습니다. 현재 코드에서 이 상태는 모델을 호출하기 전에 발생하며, 운영 Bedrock 답변 생성은 재검증이 필요합니다.
- 검색 범위는 논문 20건으로 제한됩니다. 답변의 개별 주장과 인용 근거는 검토가 필요합니다.
