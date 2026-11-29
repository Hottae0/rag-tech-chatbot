const example = "제조업에서 불량품을 자동으로 탐지하는 AI 기술에는 무엇이 있나요?";
const get = id => document.getElementById(id);

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

export function paperUrl(value) {
  return typeof value === "string" && /^https:\/\/doi\.org\/10\.\d{4,}\/[^\s<>\\]+$/.test(value)
    ? value : null;
}

function paperCard(source) {
  const card = element("article", undefined, "card");
  card.id = "paper-" + source.citation;
  card.tabIndex = -1;
  card.append(
    element("h3", `[${source.citation}] ${source.title}`),
    element("p", `출판 연도 ${source.year ?? "미확인"}`, "meta"),
    element("p", `저자 · ${source.authors.join(", ") || "미확인"}`),
    element("p", `발표 당시 소속기관 · ${source.institutions.join(", ") || "미확인"}`),
  );
  const url = paperUrl(source.url) || paperUrl(source.doi);
  if (url) {
    const link = element("a", "DOI 원문 페이지");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    card.append(link);
  }
  return card;
}

function renderAnswer(answer, sources) {
  const citations = new Set(sources.map(source => String(source.citation)));
  const parts = answer.split(/(\[\d+\])/g);
  get("answer").replaceChildren(...parts.map(part => {
    const citation = part.slice(1, -1);
    if (!/^\[\d+\]$/.test(part) || !citations.has(citation)) return document.createTextNode(part);
    const link = element("a", part, "citation");
    link.href = "#paper-" + citation;
    link.setAttribute("aria-label", `출처 ${citation}번 논문 보기`);
    return link;
  }));
}

function isSearchResponse(data) {
  return data && typeof data.status === "string" && typeof data.answer === "string"
    && Number.isFinite(data.total_time_ms) && Array.isArray(data.sources)
    && data.sources.every((source, index) => source?.citation === index + 1
      && typeof source.title === "string" && Array.isArray(source.authors)
      && Array.isArray(source.institutions));
}

function mount() {
  const form = get("search-form");
  const input = get("question");
  const status = get("search-status");
  const submit = get("submit");
  const base = document.querySelector('meta[name="techbridge-api-base"]').content.replace(/\/$/, "");

  get("example").addEventListener("click", () => {
    input.value = example;
    input.focus();
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const question = input.value.trim();
    get("results").hidden = true;
    if (!question || question.length > 500) {
      status.textContent = "기술 질문을 1~500자로 입력하세요.";
      return;
    }

    submit.disabled = true;
    form.setAttribute("aria-busy", "true");
    status.textContent = "논문을 검색하고 답변을 생성하는 중입니다…";
    try {
      const response = await fetch(`${base}/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
        signal: AbortSignal.timeout(100000),
      });
      const data = await response.json();
      if (!isSearchResponse(data)) throw new Error("Invalid search response");
      const { answer, sources } = data;
      const hasAnswer = response.ok && data.status === "ok" && Boolean(answer);
      get("answer-panel").hidden = !hasAnswer;
      if (hasAnswer) {
        get("answer").lang = /[가-힣]/.test(question) ? "ko" : "en";
        renderAnswer(answer, sources);
      }
      get("papers").replaceChildren(...sources.map(paperCard));
      get("paper-count").textContent = `${sources.length}건`;
      get("sources-panel").hidden = !sources.length;
      get("response-time").textContent = `서버 응답 시간 · ${data.total_time_ms.toLocaleString("ko-KR", { maximumFractionDigits: 1 })} ms`;
      status.textContent = hasAnswer ? "" : (data.message || "답변을 가져오지 못했습니다.");
      get("results").hidden = false;
    } catch (error) {
      status.textContent = error.name === "TimeoutError"
        ? "요청 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요."
        : "검색 API에 연결할 수 없습니다. 연결을 확인하고 다시 시도해 주세요.";
    } finally {
      submit.disabled = false;
      form.removeAttribute("aria-busy");
    }
  });
}

if (typeof document !== "undefined") mount();
