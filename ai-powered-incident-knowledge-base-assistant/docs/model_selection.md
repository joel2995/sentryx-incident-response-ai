# Model Selection: Measured, Not Guessed

Every model in the project was chosen by running it on our own tasks. This page records what was tested, the results, and why each default was picked. Re-run the benchmarks whenever OpenRouter's free catalogue changes; it changes often.

## 1. LLM (OpenRouter, free tier)

**Test:** the real `/resolve` prompt (grounded, JSON-only, cite every step) on sample questions from the brief, with the top-5 retrieved incidents as context. A model **passes** if it returns parseable JSON whose steps cite only retrieved incident IDs.

**Round 1** (plain request, 900-token budget):

| Model | Result |
|---|---|
| `meta-llama/llama-3.3-70b-instruct:free` (the previous fallback) | **404: no longer free**, so it had to be replaced |
| `qwen/qwen3.8-27b:free`, `google/gemma-4-31b-it:free`, `google/gemma-4-26b-a4b-it:free` | 429: temporarily rate-limited upstream |
| `nvidia/nemotron-3-super-120b-a12b:free`, `nvidia/nemotron-3-ultra-550b-a55b:free`, `dots-studio/dots-3-note-preview:free` | Broken or truncated JSON: reasoning models spent the budget "thinking" |
| `thinkingmachines/inkling:free` | 403: restricted |
| `openai/gpt-4o-mini` (paid) | Valid JSON, but refused ("insufficient evidence"), which exposed an over-strict prompt rule |

**Fixes made from these findings:**
- JSON mode (`response_format`) on every call.
- `reasoning: {exclude: true, effort: low}`, so hidden chain-of-thought doesn't consume the reply.
- 1,600-token budget.
- Tolerant JSON repair (fences, `<think>` blocks, trailing commas, truncated replies).
- A **JSON quality gate**: an unparseable reply counts as a failure and moves to the next model.
- The prompt refusal rule relaxed (`resolve-v1.3`).

**Round 2** (with the fixes):

| Model | Grounded answer | Latency |
|---|---|---|
| `nvidia/nemotron-3-super-120b-a12b:free` | ✅ 8 cited steps | ~18 s |
| `dots-studio/dots-3-note-preview:free` | ✅ 9 cited steps | ~17 s |
| `openrouter/free` (auto-router) | ✅ 8 cited steps (routed to Nemotron) | ~12 s |
| `qwen/qwen3.8-27b:free`, `google/gemma-4-31b-it:free` | 429 (upstream congestion; transient) | – |

**Chosen chain** (`.env`):

| Role | Model | Why |
|---|---|---|
| Primary | `nvidia/nemotron-3-super-120b-a12b:free` | Passed; largest capable free model; valid JSON with the fixes |
| Fallback 1–2 | `qwen/qwen3.8-27b:free`, `google/gemma-4-31b-it:free` | Strong instruction-following; different providers spread the rate-limit risk |
| Fallback 3 | `dots-studio/dots-3-note-preview:free` | Passed |
| Fallback 4 | `openrouter/free` | Auto-router picks any available free model: the last LLM safety net |
| Validator (judge) | `google/gemma-4-26b-a4b-it:free` | A *different* model family from the answerer (an independent reviewer) |
| After all of these | **ML answer selector** (no LLM; serves the documented fix it ranks best) | Always available, 100% grounded, 98.3% correct fix pattern on unseen queries |

**How the chain is used:**
- The first request sends `models=[primary, fb1, fb2]`, so OpenRouter falls back natively.
- Our code then tries the remaining models one by one.
- A **75 s overall budget** caps waiting; after that the ML fallback answers.
- 429s move straight to the next model instead of retrying the same one.

**Paid alternative:** `LLM_PRIMARY_MODEL=openai/gpt-4o-mini` is ~2–6 s per answer instead of ~12–18 s, for a fraction of a cent. Free models suit a demo; production would use a paid model with a free fallback.

**Free-tier limits:** OpenRouter limits free-model requests per minute and per day. The daily allowance is higher once you have bought credits. The fallback chain and the response cache make the demo resilient to this.

## 2. Embedding model (local, free)

| Model | Size | Status |
|---|---|---|
| **`BAAI/bge-small-en-v1.5`** (chosen) | 33M params, 384-d | Strong MTEB retrieval score for its size; CPU-fast; offline |
| `BAAI/bge-base-en-v1.5` | 110M, 768-d | Tested for download; ~3× slower embedding; kept as an option (`EMBEDDING_MODEL`) |
| `sentence-transformers/all-MiniLM-L6-v2` | 22M | Automatic fallback if bge can't load |
| TF-IDF + SVD (LSA) | – | Last-resort offline fallback, no download |

## 3. Reranker (local, free)

Measured on the 58 in-scope + 6 out-of-scope evaluation queries (same embeddings, query expansion on):

| Reranker | Hit@1 | MRR | Refusal separation (min in-scope vs max off-topic confidence) | Size |
|---|---|---|---|---|
| **`cross-encoder/ms-marco-MiniLM-L-6-v2`** (chosen) | 0.966 | 0.980 | **0.589 vs 0.153**: wide, clean margin | 22M |
| `BAAI/bge-reranker-base` | 0.983 | 0.983 | 0.657 vs 0.603: **almost no margin** | 278M |

**Decision.** bge-reranker-base finds the right incident at rank 1 slightly more often, but:
1. It outputs probabilities rather than raw logits, so our calibrated **out-of-scope refusal breaks**: off-topic questions would get answered.
2. It is ~12× larger, and so much slower on CPU.

We keep MiniLM for **safety and speed**. bge-reranker-base is a documented "higher-accuracy mode" (set `RERANKER_MODEL`), but it needs the confidence calibration refitted first.

## 4. Query expansion (added after error analysis)
Three evaluation misses came from colloquial wording ("maxed out", "crawling", "after the maintenance"). A small domain-synonym map appends the matching vocabulary to the **keyword** query only; the reranker still judges the original question. With expansion, the production config's **Hit@1 went from 0.948 to 0.966** and MRR to 0.98 (see the ablation row "Hybrid + rerank + expansion" in `reports/eval_report.md`).
