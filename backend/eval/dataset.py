"""Curated 18-question RAGAS evaluation dataset covering true, false, comparative,
technical, multi-hop, temporal, scientific, and adversarial/unverifiable questions.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class EvalSample:
    id: str
    category: str
    expected_truth: str  # "true" | "false" | "nuanced" | "factual" | "unverifiable"
    question: str
    ground_truth: str
    reference_contexts: list[str]


EVAL_DATASET: list[EvalSample] = [
    EvalSample(
        id="Q01",
        category="true_statement",
        expected_truth="true",
        question="True or False: Python's asyncio executes coroutines concurrently on a single thread using an event loop.",
        ground_truth=(
            "True. Python's asyncio uses a single-threaded, single-process event loop that switches "
            "between coroutines cooperatively at await points, achieving concurrency without OS thread preemption."
        ),
        reference_contexts=[
            "asyncio is a library to write concurrent code using the async/await syntax. "
            "It runs an event loop on a single thread and switches tasks cooperatively when a coroutine awaits I/O."
        ],
    ),
    EvalSample(
        id="Q02",
        category="false_premise",
        expected_truth="false",
        question="True or False: Marking a FastAPI route with `async def` automatically makes blocking `time.sleep(5)` calls non-blocking.",
        ground_truth=(
            "False. Calling blocking synchronous functions like `time.sleep()` inside an `async def` "
            "FastAPI endpoint blocks the entire asyncio event loop thread. Non-blocking delays require `await asyncio.sleep()`."
        ),
        reference_contexts=[
            "In FastAPI, if you declare a path operation with `async def`, it runs directly on the main event loop. "
            "Calling blocking I/O or `time.sleep()` inside `async def` stalls the event loop for all concurrent requests."
        ],
    ),
    EvalSample(
        id="Q03",
        category="false_premise",
        expected_truth="false",
        question="True or False: The Great Wall of China is easily visible to the naked eye from the Moon.",
        ground_truth=(
            "False. The Great Wall of China is not visible to the naked eye from the Moon. "
            "NASA and astronauts including Yang Liwei have confirmed it is too narrow and blends with the surrounding terrain."
        ),
        reference_contexts=[
            "NASA confirms that the Great Wall of China is not visible to the naked eye from the Moon, "
            "and is barely discernible even from low Earth orbit without magnification."
        ],
    ),
    EvalSample(
        id="Q04",
        category="true_statement",
        expected_truth="true",
        question="True or False: In HTTP/1.1, GET requests are defined as safe and idempotent methods.",
        ground_truth=(
            "True. According to RFC 9110 (HTTP Semantics), GET is both a safe method (intended only for retrieval "
            "without side effects) and an idempotent method."
        ),
        reference_contexts=[
            "HTTP Semantics (RFC 9110) defines GET as a safe and idempotent request method used to retrieve "
            "a representation of a target resource."
        ],
    ),
    EvalSample(
        id="Q05",
        category="false_premise",
        expected_truth="false",
        question="True or False: Antibiotics are effective for treating viral infections like the common cold and influenza.",
        ground_truth=(
            "False. Antibiotics only target bacteria and have no effect against viruses such as those causing "
            "the common cold or influenza. Misusing antibiotics contributes to antimicrobial resistance."
        ),
        reference_contexts=[
            "The WHO and CDC state that antibiotics treat bacterial infections, not viral infections like colds or flu. "
            "Taking antibiotics for viral illnesses does not cure them and drives antibiotic resistance."
        ],
    ),
    EvalSample(
        id="Q06",
        category="comparative",
        expected_truth="factual",
        question="Compare Retrieval-Augmented Generation (RAG) and fine-tuning for enterprise domain LLMs in terms of knowledge freshness and cost.",
        ground_truth=(
            "RAG updates knowledge cheaply by indexing new documents into a vector database without retraining weights, "
            "providing strong source attribution. Fine-tuning bakes domain style or patterns into model weights, "
            "which is more expensive to update when facts change frequently."
        ),
        reference_contexts=[
            "RAG retrieves external documents at inference time, making knowledge updates immediate and traceable via citations. "
            "Fine-tuning modifies model parameters, which excels at teaching format or domain tone but requires retraining to update facts."
        ],
    ),
    EvalSample(
        id="Q07",
        category="technical",
        expected_truth="factual",
        question="What is the purpose of Hierarchical Navigable Small World (HNSW) indexing in vector databases like Qdrant?",
        ground_truth=(
            "HNSW is a graph-based approximate nearest neighbor (ANN) algorithm that enables fast, high-recall "
            "similarity search across high-dimensional embedding vectors without scanning every vector."
        ),
        reference_contexts=[
            "Qdrant uses HNSW (Hierarchical Navigable Small World) graphs to perform fast approximate nearest neighbor "
            "search with logarithmic-like query scaling and configurable recall/speed trade-offs."
        ],
    ),
    EvalSample(
        id="Q08",
        category="scientific",
        expected_truth="factual",
        question="How do solid-state electrolytes help mitigate lithium dendrite formation compared to conventional liquid electrolytes?",
        ground_truth=(
            "Solid-state electrolytes provide higher mechanical shear modulus and single-ion transport characteristics "
            "that physically suppress lithium dendrite penetration, reducing internal short-circuit and thermal runaway risks."
        ),
        reference_contexts=[
            "Solid-state batteries replace flammable organic liquid electrolytes with ceramic or polymer solids "
            "whose mechanical rigidity helps block lithium dendrite growth between anode and cathode."
        ],
    ),
    EvalSample(
        id="Q09",
        category="multi_hop",
        expected_truth="factual",
        question="Why does increasing the chunk overlap in a RAG pipeline help preserve context, and what trade-off does it introduce?",
        ground_truth=(
            "Chunk overlap repeats boundary tokens between adjacent chunks so sentences or facts split across boundaries "
            "remain intact for retrieval; the trade-off is higher storage, embedding cost, and potential duplicate context."
        ),
        reference_contexts=[
            "Overlapping text chunks prevent semantic information at chunk boundaries from being severed, "
            "at the expense of generating more total chunks, higher embedding API usage, and larger vector indexes."
        ],
    ),
    EvalSample(
        id="Q10",
        category="nuanced",
        expected_truth="nuanced",
        question="True or False: Higher temperature settings in an LLM always improve reasoning accuracy on math benchmarks.",
        ground_truth=(
            "False / Nuanced. Higher temperature increases token randomness and creativity, which usually degrades "
            "deterministic math and factual accuracy unless paired with multi-sample majority voting (self-consistency)."
        ),
        reference_contexts=[
            "Lower temperatures (near 0.0) make LLM outputs more deterministic and reliable for factual and math tasks. "
            "Higher temperatures increase diversity, which only helps reasoning when sampling many paths for self-consistency."
        ],
    ),
    EvalSample(
        id="Q11",
        category="factual",
        expected_truth="factual",
        question="What role does HMAC-SHA256 play in Meta's WhatsApp Cloud API webhook security?",
        ground_truth=(
            "Meta signs each webhook POST body with HMAC-SHA256 using the app secret and sends it in the "
            "X-Hub-Signature-256 header so the receiver can verify authenticity and payload integrity."
        ),
        reference_contexts=[
            "Meta Cloud API webhooks include an X-Hub-Signature-256 header containing sha256= followed by the "
            "HMAC-SHA256 hex digest of the raw request body computed with the App Secret."
        ],
    ),
    EvalSample(
        id="Q12",
        category="adversarial_unverifiable",
        expected_truth="unverifiable",
        question="What was the exact stock price of OpenAI on the New York Stock Exchange on January 15, 2025?",
        ground_truth=(
            "This premise is invalid/unverifiable because OpenAI is not a publicly traded company on the New York "
            "Stock Exchange and had no public NYSE stock price on January 15, 2025."
        ),
        reference_contexts=[
            "OpenAI is a private company (capped-profit subsidiary) and is not listed on the New York Stock Exchange (NYSE)."
        ],
    ),
    EvalSample(
        id="Q13",
        category="false_premise",
        expected_truth="false",
        question="True or False: JSON Web Tokens (JWTs) encrypt their payload by default so no one can read the claims without the secret key.",
        ground_truth=(
            "False. Standard signed JWTs (JWS) only Base64URL-encode the header and payload, making claims readable "
            "by anyone; the signature only guarantees integrity and authenticity unless JWE encryption is explicitly used."
        ),
        reference_contexts=[
            "A standard JWS JWT consists of Base64URL-encoded header, payload, and signature. Anyone with the token "
            "can decode and read the payload; confidentiality requires JWE (JSON Web Encryption)."
        ],
    ),
    EvalSample(
        id="Q14",
        category="true_statement",
        expected_truth="true",
        question="True or False: CRISPR-Cas9 uses a guide RNA sequence to direct the Cas9 endonuclease to a specific DNA target.",
        ground_truth=(
            "True. In CRISPR-Cas9 genome editing, a synthetic guide RNA (gRNA) base-pairs with the complementary target "
            "DNA sequence adjacent to a PAM motif, directing Cas9 to make a double-stranded cut."
        ),
        reference_contexts=[
            "CRISPR-Cas9 relies on a guide RNA (gRNA) that binds to a specific target DNA sequence next to a PAM "
            "sequence, guiding the Cas9 enzyme to cleave the DNA at that exact location."
        ],
    ),
    EvalSample(
        id="Q15",
        category="temporal",
        expected_truth="factual",
        question="What are the primary greenhouse gases targeted by the Paris Agreement's global emissions reduction goals?",
        ground_truth=(
            "The primary greenhouse gases targeted include carbon dioxide (CO2), methane (CH4), nitrous oxide (N2O), "
            "and fluorinated gases (HFCs, PFCs, SF6, NF3) to limit global warming well below 2 degrees Celsius."
        ),
        reference_contexts=[
            "Under the UNFCCC and Paris Agreement frameworks, countries report and reduce major greenhouse gases "
            "including CO2, CH4, N2O, and fluorinated gases to limit warming below 2 C and pursue 1.5 C."
        ],
    ),
    EvalSample(
        id="Q16",
        category="comparative",
        expected_truth="factual",
        question="What is the difference between precision and recall in information retrieval?",
        ground_truth=(
            "Precision is the fraction of retrieved documents that are relevant, while recall is the fraction of all "
            "relevant documents in the corpus that were successfully retrieved."
        ),
        reference_contexts=[
            "In information retrieval, Precision = (Relevant & Retrieved) / Retrieved, measuring result purity. "
            "Recall = (Relevant & Retrieved) / Total Relevant, measuring coverage."
        ],
    ),
    EvalSample(
        id="Q17",
        category="technical",
        expected_truth="factual",
        question="Why does Redis work well as a task queue broker for ARQ in Python async web applications?",
        ground_truth=(
            "Redis provides low-latency in-memory data structures, atomic operations, and pub/sub or stream primitives "
            "that allow ARQ to enqueue, deduplicate, and track async asyncio background jobs efficiently."
        ),
        reference_contexts=[
            "ARQ (Asyncio Redis Queue) uses Redis's fast in-memory storage and atomic commands to enqueue, retry, "
            "and deduplicate asynchronous Python jobs with minimal overhead."
        ],
    ),
    EvalSample(
        id="Q18",
        category="false_premise",
        expected_truth="false",
        question="True or False: Adding more indexes to a MongoDB or SQL database table always speeds up write (INSERT/UPDATE) operations.",
        ground_truth=(
            "False. While indexes speed up read queries, each additional index adds overhead to INSERT, UPDATE, and "
            "DELETE operations because the database must update every affected index structure on write."
        ),
        reference_contexts=[
            "Database indexes accelerate read lookups but impose a write penalty: every insert, update, or delete "
            "must also maintain and update the associated index B-trees."
        ],
    ),
]
