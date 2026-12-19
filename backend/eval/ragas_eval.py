"""RAGAS evaluation runner for the Research Agent.

Supports two modes:
1. ``reference`` (default): Generates answers grounded on each sample's
   ``reference_contexts`` using the configured Groq/LiteLLM client and evaluates
   them with RAGAS metrics. Fast and deterministic for regression checks.
2. ``live``: Runs the full research pipeline (web + academic search, Qdrant
   indexing, claim verification, report writer) for each question and evaluates
   the live retrieved contexts and synthesized answers with RAGAS.

Usage:
    python -m eval.ragas_eval --mode reference --limit 5
    python -m eval.ragas_eval --mode live
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain_core.callbacks import Callbacks
from langchain_core.outputs import Generation, LLMResult
from ragas import EvaluationDataset, RunConfig, SingleTurnSample, evaluate
from ragas.embeddings import BaseRagasEmbeddings
from ragas.llms import BaseRagasLLM

from app.controller.planner_step import plan_sub_questions
from app.controller.researcher_step import run_parallel_research
from app.controller.verifier_step import verify_claims
from app.controller.writer_step import write_report
from app.services import embedding_client, llm_client
from app.utils.budget import drop_budget, get_budget
from eval.dataset import EVAL_DATASET, EvalSample

log = logging.getLogger(__name__)


def _load_metrics():
    """Import RAGAS metrics across 0.2.x / 0.3.x versions."""
    from ragas import metrics as m

    selected = []
    for cls_name in (
        "Faithfulness",
        "ResponseRelevancy",
        "AnswerRelevancy",
        "LLMContextPrecisionWithReference",
        "ContextPrecision",
        "LLMContextRecall",
        "ContextRecall",
        "AnswerCorrectness",
    ):
        cls = getattr(m, cls_name, None)
        if cls is not None:
            # Avoid adding duplicate metric families
            if cls_name == "AnswerRelevancy" and any(type(x).__name__ == "ResponseRelevancy" for x in selected):
                continue
            if cls_name == "ContextPrecision" and any(
                type(x).__name__ == "LLMContextPrecisionWithReference" for x in selected
            ):
                continue
            if cls_name == "ContextRecall" and any(type(x).__name__ == "LLMContextRecall" for x in selected):
                continue
            selected.append(cls())
    return selected


class ProjectRagasLLM(BaseRagasLLM):
    """RAGAS LLM adapter backed by ``app.services.llm_client`` (Groq/LiteLLM)."""

    def generate_text(
        self,
        prompt: Any,
        n: int = 1,
        temperature: float = 0.0,
        stop: list[str] | None = None,
        callbacks: Callbacks = None,
    ) -> LLMResult:
        return asyncio.run(self.agenerate_text(prompt, n=n, temperature=temperature, stop=stop, callbacks=callbacks))

    async def agenerate_text(
        self,
        prompt: Any,
        n: int = 1,
        temperature: float = 0.0,
        stop: list[str] | None = None,
        callbacks: Callbacks = None,
    ) -> LLMResult:
        prompt_str = prompt.to_string() if hasattr(prompt, "to_string") else str(prompt)
        generations: list[Generation] = []
        for _ in range(max(1, n)):
            await asyncio.sleep(1.0)  # polite pacing to stay under Groq RPM/TPM limits
            text = await llm_client.complete(
                "main",
                "You are a precise evaluation judge. Follow formatting instructions strictly.",
                prompt_str,
                max_tokens=1500,
                temperature=temperature,
            )
            generations.append(Generation(text=text))
        return LLMResult(generations=[generations])

    def is_finished(self, response: LLMResult) -> bool:
        return True


class ProjectRagasEmbeddings(BaseRagasEmbeddings):
    """RAGAS Embeddings adapter backed by ``app.services.embedding_client``."""

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        import litellm
        from app.config import settings

        response = litellm.embedding(
            model=settings.embedding_model,
            input=texts,
            api_key=settings.embedding_api_key,
            timeout=60,
        )
        return [item["embedding"] if isinstance(item, dict) else item.embedding for item in response.data]

    async def aembed_query(self, text: str) -> list[float]:
        vectors = await embedding_client.embed([text])
        return vectors[0]

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await embedding_client.embed(texts)


async def generate_reference_answer(sample: EvalSample) -> tuple[str, list[str]]:
    """Answer a question using only its reference contexts via the project's LLM."""
    context_block = "\n\n".join(f"[{i + 1}] {ctx}" for i, ctx in enumerate(sample.reference_contexts))
    system = (
        "Answer the user's question accurately and concisely using ONLY the provided context. "
        "If the question is a True/False question, start with 'True.' or 'False.' (or state if "
        "the premise is unverifiable/invalid) and briefly explain why."
    )
    user = f"Context:\n{context_block}\n\nQuestion: {sample.question}"
    answer = await llm_client.complete("main", system, user, max_tokens=400, temperature=0.0)
    return answer.strip(), sample.reference_contexts


async def generate_live_answer(sample: EvalSample) -> tuple[str, list[str]]:
    """Run the live research pipeline for one question and return answer + retrieved quotes."""
    job_id = f"eval-{sample.id}-{uuid.uuid4().hex[:8]}"
    report_id = uuid.uuid4().hex
    user_key = f"eval:{sample.id}"
    get_budget(job_id)
    try:
        brief, sub_questions = await plan_sub_questions(sample.question, "quick", job_id, user_key)
        evidence = await run_parallel_research(sub_questions, user_key, report_id, job_id)
        verified = await verify_claims(evidence, job_id)
        result = await write_report(sample.question, brief, verified, {}, "quick", job_id)
        contexts = [item.get("quote", "") for item in verified if item.get("quote")] or [
            item.get("claim", "") for item in evidence if item.get("claim")
        ]
        if not contexts:
            contexts = ["No external context retrieved."]
        return (result.get("reply") or "").strip(), contexts
    finally:
        drop_budget(job_id)


def check_truth_alignment(sample: EvalSample, answer: str) -> bool | None:
    """Check whether True/False/Unverifiable questions align with expected polarity."""
    lower = answer.lower()
    if sample.expected_truth == "true":
        return "true" in lower[:60] and "false" not in lower[:25]
    if sample.expected_truth == "false":
        return "false" in lower[:60] or "not " in lower[:80] or "no," in lower[:40]
    if sample.expected_truth == "unverifiable":
        return any(
            kw in lower for kw in ("not publicly traded", "private", "unverifiable", "cannot", "invalid", "not listed")
        )
    return None


async def build_evaluation_samples(
    samples: list[EvalSample],
    mode: str = "reference",
) -> tuple[list[SingleTurnSample], list[dict]]:
    """Generate responses and build RAGAS ``SingleTurnSample`` objects."""
    ragas_samples: list[SingleTurnSample] = []
    details: list[dict] = []

    generator = generate_live_answer if mode == "live" else generate_reference_answer

    for idx, sample in enumerate(samples):
        if idx > 0:
            await asyncio.sleep(1.5)  # pace requests to avoid Groq rate limits
        answer, contexts = await generator(sample)
        ragas_samples.append(
            SingleTurnSample(
                user_input=sample.question,
                response=answer,
                retrieved_contexts=contexts,
                reference=sample.ground_truth,
            )
        )
        details.append(
            {
                "id": sample.id,
                "category": sample.category,
                "expected_truth": sample.expected_truth,
                "question": sample.question,
                "ground_truth": sample.ground_truth,
                "answer": answer,
                "contexts": contexts,
                "truth_aligned": check_truth_alignment(sample, answer),
            }
        )
    return ragas_samples, details


def run_ragas_evaluation(
    samples: list[EvalSample] | None = None,
    mode: str = "reference",
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute end-to-end RAGAS evaluation and save JSON + Markdown reports."""
    selected = samples or EVAL_DATASET
    ragas_samples, details = asyncio.run(build_evaluation_samples(selected, mode=mode))
    dataset = EvaluationDataset(samples=ragas_samples)
    metrics = _load_metrics()

    result = evaluate(
        dataset=dataset,
        metrics=metrics,
        llm=ProjectRagasLLM(),
        embeddings=ProjectRagasEmbeddings(),
        run_config=RunConfig(max_workers=1, timeout=180, max_retries=5),
        raise_exceptions=False,
    )

    df = result.to_pandas()
    metric_cols = [c for c in df.columns if c not in ("user_input", "retrieved_contexts", "response", "reference")]
    averages = {
        col: round(float(df[col].dropna().mean()), 4) if not df[col].dropna().empty else None
        for col in metric_cols
    }

    for idx, row in df.iterrows():
        if idx < len(details):
            details[idx]["scores"] = {
                col: (round(float(row[col]), 4) if row[col] == row[col] else None) for col in metric_cols
            }

    truth_checks = [d["truth_aligned"] for d in details if d["truth_aligned"] is not None]
    truth_accuracy = round(sum(1 for x in truth_checks if x) / len(truth_checks), 4) if truth_checks else None

    summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "num_questions": len(details),
        "averages": averages,
        "truth_alignment_accuracy": truth_accuracy,
        "results": details,
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "ragas_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        md_lines = [
            f"# RAGAS Evaluation Report ({mode} mode)",
            f"- Timestamp: {summary['timestamp']}",
            f"- Total questions: {summary['num_questions']}",
            f"- Truth alignment accuracy: {truth_accuracy}",
            "",
            "## Aggregate Metric Scores",
            *[f"- **{k}**: {v}" for k, v in averages.items()],
            "",
            "## Per-Question Summary",
            "| ID | Category | Truth Aligned | Scores |",
            "| --- | --- | --- | --- |",
        ]
        for d in details:
            scores_str = ", ".join(f"{k}={v}" for k, v in d.get("scores", {}).items())
            md_lines.append(f"| {d['id']} | {d['category']} | {d['truth_aligned']} | {scores_str} |")
        (output_dir / "ragas_report.md").write_text("\n".join(md_lines), encoding="utf-8")

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run RAGAS evaluation on the Research Agent dataset.")
    parser.add_argument("--mode", choices=["reference", "live"], default="reference")
    parser.add_argument("--limit", type=int, default=0, help="Evaluate only first N questions (0 = all).")
    parser.add_argument("--output-dir", default="eval/results", help="Directory for evaluation artifacts.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    samples = EVAL_DATASET[: args.limit] if args.limit > 0 else EVAL_DATASET
    summary = run_ragas_evaluation(samples=samples, mode=args.mode, output_dir=Path(args.output_dir))
    print(json.dumps({"averages": summary["averages"], "truth_alignment_accuracy": summary["truth_alignment_accuracy"]}, indent=2))
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    sys.exit(main())
