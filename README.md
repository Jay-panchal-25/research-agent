# Research Agent 🔬

An autonomous deep research assistant with a **Claude-themed React Web UI** and **WhatsApp Cloud API** integration. It conducts verified multi-source web and academic research, cross-checks claims against verbatim source quotes, and delivers insightful summaries along with cited PDF reports.

---

## ✨ Features

- **🎨 Claude-Themed Web Chat UI:** Clean React + Tailwind CSS interface with warm alabaster/stone & terracotta palette, dark mode toggle, session history, live research stage progress, expandable citations, and one-click PDF downloads.
- **💬 WhatsApp Integration (Preserved):** Full Meta WhatsApp Cloud API webhook, signature verification, allowlist, and ARQ background worker flow remain intact.
- **⚡ Pure Async Python Pipeline:** Native `asyncio.gather` parallel research across sub-questions with zero heavy agent-framework overhead.
- **🌐 Multi-Source Deep Research:** Searches both real-time web sources (DuckDuckGo) and academic papers (arXiv & OpenAlex/Semantic Scholar).
- **🛡️ Fact-Checked & Quote-Grounded:** Extracts and verifies claims against verbatim source text before writing reports.
- **📄 Executive PDF Dossiers:** Compiles formatted research reports with clickable citations using ReportLab.
- **📊 RAGAS Evaluation Suite:** 18-question curated evaluation dataset covering true, false-premise, comparative, technical, scientific, and adversarial/unverifiable queries.

---

## 📂 Project Structure

```
research-agent/
├── backend/
│   ├── app/
│   │   ├── controller/           # Pipeline orchestration (WhatsApp & Web)
│   │   │   ├── pipeline.py       # Core & WhatsApp pipeline
│   │   │   ├── web_pipeline.py   # Web chat pipeline with live step progress
│   │   │   ├── router_step.py    # Intent & depth classification
│   │   │   ├── planner_step.py   # Query decomposition into sub-questions
│   │   │   ├── researcher_step.py# Parallel search, fetch & claim extraction
│   │   │   ├── critic_step.py    # Evidence sufficiency & gap analysis
│   │   │   ├── verifier_step.py  # Batch claim-vs-quote verification
│   │   │   ├── writer_step.py    # Report & summary synthesis
│   │   │   └── webhook_controller.py
│   │   ├── database/             # MongoDB & Qdrant clients
│   │   ├── model/                # Pydantic schemas
│   │   ├── routers/              # FastAPI routes (health, webhook, chat)
│   │   ├── services/             # LLM, embedding, WhatsApp & search tools
│   │   ├── utils/                # Prompts, PDF builder, budget, text helpers
│   │   ├── config.py             # Environment settings
│   │   ├── main.py               # FastAPI app + in-process ARQ worker
│   │   └── worker.py             # Standalone ARQ worker settings
│   ├── eval/
│   │   ├── dataset.py            # 18 diverse evaluation questions + ground truths
│   │   └── ragas_eval.py         # RAGAS evaluation runner (reference & live modes)
│   ├── scripts/
│   │   ├── doctor.py             # Preflight health check
│   │   ├── send_test_message.py  # Signed WhatsApp webhook simulator
│   │   └── test_pipeline.py      # Local pipeline dry-run
│   ├── Dockerfile                # Backend container image
│   └── requirements.txt          # Python dependencies
├── frontend/
│   ├── src/
│   │   ├── components/           # Sidebar, MessageItem, ResearchProgress
│   │   ├── api.js                # Backend REST API client
│   │   ├── App.jsx               # Main Claude-themed chat interface
│   │   ├── index.css             # Tailwind + prose styling
│   │   └── main.jsx              # React entry point
│   ├── Dockerfile                # Multi-stage Vite build + Nginx proxy
│   ├── nginx.conf                # Nginx reverse proxy for /api, /health, /webhook
│   ├── package.json              # Frontend dependencies
│   ├── tailwind.config.js        # Claude color palette & typography
│   └── vite.config.js            # Vite dev server proxy
├── .env.example                  # Environment variable template
└── docker-compose.yml            # Redis, MongoDB, Qdrant, Backend & Frontend
```

---

## 🚀 Quick Start (Local Development)

### 1. Prerequisites
- **Python 3.10+**
- **Node.js 20+**
- **Docker Desktop** (for Redis, MongoDB, and Qdrant)
- **API Keys:** Groq (`GROQ_API_KEY`) and Google Gemini (`EMBEDDING_API_KEY`)

### 2. Environment & Databases
```powershell
copy .env.example .env
# Fill in GROQ_API_KEY, EMBEDDING_API_KEY (and WhatsApp keys if using WhatsApp)

docker compose up -d redis mongo qdrant
```

### 3. Run Backend
```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r backend\requirements.txt

cd backend
uvicorn app.main:app --reload --port 8000
```

### 4. Run Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser.

---

## 🐳 Docker Compose (Full Stack)

Build and start Redis, MongoDB, Qdrant, Backend, and Frontend together:
```powershell
docker compose up --build -d
```
- **Web UI:** `http://localhost:3000`
- **Backend API:** `http://localhost:8000`

---

## 🧪 RAGAS Evaluation & Health Checks

Run from the `backend/` directory:

- **Run RAGAS evaluation (uses Groq & Gemini keys from `.env`):**
  ```powershell
  cd backend
  ..\venv\Scripts\python.exe -m eval.ragas_eval --mode reference
  # Or evaluate the full live web/academic pipeline:
  ..\venv\Scripts\python.exe -m eval.ragas_eval --mode live
  ```
- **Preflight health & WhatsApp checks:**
  ```powershell
  cd backend
  ..\venv\Scripts\python.exe -m scripts.doctor
  ```

### Latest Evaluation Results (Reference Mode, 18-Question Dataset)

| Metric | Score | Notes |
| --- | --- | --- |
| **Truth Alignment Accuracy** | `1.00` (9/9) | 100% across all True, False-Premise & Unverifiable questions (`Q01`–`Q18`) |
| **Faithfulness** | `1.00` | `0.90` across 5-question full judge run |
| **Context Precision** | `1.00` | `1.00` across 5-question full judge run |
| **Context Recall** | `1.00` | `0.8667` across 5-question full judge run |
| **Answer Relevancy** | `0.8801` | `0.9043` across 5-question full judge run |

Full report artifacts: [`backend/eval/results/ragas_report.md`](backend/eval/results/ragas_report.md) and [`backend/eval/results/ragas_report.json`](backend/eval/results/ragas_report.json). *(Note: Full 18-question RAGAS judging requires ~90 judge LLM calls; on Groq's free tier, running with `--limit 5` avoids hitting the daily RPD limit.)*
