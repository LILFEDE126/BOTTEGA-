# Bottega Leonardesca & THE Engine

[![Pure Unit Tests](https://img.shields.io/badge/tests-106%20passed-brightgreen?style=flat-square&logo=pytest)](tests/test_bottega.py)
[![Architecture](https://img.shields.io/badge/THE%20Hierarchy-5%20Acyclic%20Rings%20(EWD196)-blue?style=flat-square)](config.py)
[![Zero Frameworks](https://img.shields.io/badge/Dependencies-Zero%20LangChain%20%2F%20LlamaIndex-orange?style=flat-square)](requirements.txt)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg?style=flat-square)](LICENSE)

**Deterministic Hybrid RAG (HNSW + Full-Text RRF), Static AST Inspection & Closed-Loop Multilingual Diagnostic Solver for Local LLMs and Free Cloud APIs — Zero Frameworks.**

<p align="center">
  <img src="assets/bottega_architecture_en.svg" alt="Bottega Leonardesca & THE Engine — Deterministic Hybrid RAG & Closed-Loop Diagnostic Architecture" width="100%"/>
</p>

Large Language Models fail in production for two structural reasons:
1. **Hallucination on empty memory:** when the context lacks the required datum, a standard LLM guesses by statistical plausibility instead of stopping to request or fetch the missing fact.
2. **Spurious fusion ("clutter effect" / *effetto mucchio*):** when a traditional RAG retrieves multiple heterogeneous chunks, the model blends steps from incompatible procedures and invents numbers absent from the official source.

**Bottega Leonardesca & THE Engine** eliminates both failure modes by replacing opaque frameworks (LangChain / LlamaIndex) with a strictly stratified **13-module Python architecture** across **5 acyclic rings (`Layers 0..4`)**, inspired by E. W. D.'s `THE` multiprogramming system (`EWD196`, `EWD310`), L.'s empirical method, and the production guardrails proven on the **Assistant** customs system.

---

## Architecture: 5 Acyclic Rings (`EWD196` / `EWD310`)

Every module at layer $L$ may import **exclusively** modules at layer $< L$. Both the acyclic dependency graph and the **complete absence of inline `#` comments** across all 13 application modules are enforced by automated AST and tokenizer tests (`tests/test_bottega.py`).

| Layer | Modules | Engineering Responsibilities & Guards | Dependencies |
| :--- | :--- | :--- | :--- |
| **Layer 0** *(Foundation)* | `config.py`<br>`logging_bottega.py`<br>`anatomia_ast.py` | Threshold invariant validation, immutable `MappingProxyType` hierarchy, multi-provider endpoints (Ollama, Gemini Free, Groq Free, OpenRouter Free), `prod` password guard, UTC ISO-8601 structured logging, pure AST parser. | Standard Library / `.env` only |
| **Layer 1** *(Pure Math & Concurrency)* | `geometria_semaforo.py`<br>`grounding_numerico.py`<br>`ispezione_moduli.py`<br>`presidio_concorrenza.py` | $L_2$ normalization, cosine similarity, pure **Reciprocal Rank Fusion** ($K=60$, weights `1.0 / 1.0 / 1.3`), Guarded Semaphore (`EWD472`), exact `Decimal` rounding (`EWD145`), thousands (`14.400`) vs decimal (`14,4`) separation, **Tri-Color Write Barrier** (`EWD496A`), thread-safe Secretary with $P/V$ Semaphore (`EWD123`), `Holyness Counter` (`EWD113`) and **Banker's Algorithm** (`EWD116`). | **Layer 0** only *(Zero DB, Zero Network)* |
| **Layer 2** *(I/O Connectors)* | `store_pgvector.py`<br>`client_ollama.py` | Transactional PostgreSQL + `pgvector` context manager with `BaseException` rollback, guaranteed `conn.close()` in `finally`, deterministic 768-dim local L2 embedding fallback; HTTP client with cross-lingual query translation (`EN/ES -> IT`), **Self-Stabilization** (`EWD426`), `HTTP 429` exponential backoff and strictly decreasing variant $t > 0$ (`EWD316`). | **Layers 0..1** |
| **Layer 3** *(Domain Orchestration)* | `risolutore_artigiano.py`<br>`cascata_strutturata.py`<br>`seed_bottega.py` | **Closed-Loop Diagnostic Solver** ("Zero Clutter" + cascading external search: *Handbook $\rightarrow$ Gemini/OpenRouter AI Web Search $\rightarrow$ DuckDuckGo/Wikipedia JSON API* on `ROJO` + binary field falsification + Free Web Bridge), **3-Layer Code Review Cascade** (Strato L $\rightarrow$ Strato A $\rightarrow$ Strato D). | **Layers 0..2** |
| **Layer 4** *(Presentation)* | `app.py` | Multilingual Streamlit Dashboard (`EN / ES / IT`) with Free Cloud API selector, local PostgreSQL document uploader, Graphviz DOT call graph, and Free Web Bridge for ChatGPT / DeepSeek / Gemini. | **Layers 0..3** |

---

## Quick Start & Verification

### 1. Run the 106 Pure Unit Tests & Synthetic E2E Benchmark (Zero Network, Zero DB, Zero LLM)
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -v
# Run modular Ring 0..4 + v39 AppTest/Ingestion/API English QA suites:
python -m pytest tests/test_ring*_en.py tests/test_v39_remaining_gaps_en.py tests/test_app_runtime_en.py tests/test_ingestion_resilience_en.py -v
python benchmarks/valuta_benchmark_verticale.py --check-only
python benchmarks/valuta_e2e_reale.py --dry-run
# Optional real side-by-side comparison (LLM_NUDO vs LLM_CON_BOTTEGA) against an env-configured LLM:
# python benchmarks/valuta_e2e_reale.py --live --max-cases 15 --output C:\path\outside\repo\e2e_live.json
```

### Architecture & English Module Map (5 Acyclic THE Rings — EWD196)

| Ring | Module | English Architectural Role |
| :---: | :--- | :--- |
| **0** | `config.py` | Validated env/secrets configuration, thresholds, primary-source whitelist, and provider endpoint resolution |
| **0** | `logging_bottega.py` | Non-blocking `QueueHandler` UTC JSON/text logging with centralized secret redaction |
| **0** | `anatomia_ast.py` | Pure static AST analyzer for bare `except:`, unbounded loops, mutable globals, and call graphs |
| **1** | `geometria_semaforo.py` | L2 vector normalization, cosine similarity, 3-way RRF (`K=60`), EWD472 guarded semaphore, and 3-mode DAG router |
| **1** | `grounding_numerico.py` | Exact `Decimal (ROUND_HALF_UP)` arithmetic, Tri-Color Write-Barrier (EWD496A), per-number traceability, and Tab 4C math |
| **1** | `ispezione_moduli.py` | AST enforcement of strict acyclic ring hierarchy (`EWD196`) + Radon cyclomatic complexity |
| **1** | `presidio_concorrenza.py` | Banker's Algorithm (`EWD116`), P/V semaphores (`EWD123`), and Holyness Counter (`EWD113`) |
| **2** | `store_pgvector.py` | Session-isolated RAM stores with TTL, multi-tenant PostgreSQL + `pgvector` hybrid retrieval, and local PDF extraction |
| **2** | `client_ollama.py` | Agnostic LLM adapter (Ollama, OpenAI-compatible, Gemini/Groq/OpenRouter) with EWD426 JSON self-stabilization |
| **3** | `seed_bottega.py` | Reference knowledge base seeding, primary-source tiering, and external lookup connectors |
| **3** | `cascata_strutturata.py` | Structured Python-first deterministic audit cascade (Layers L -> A -> D) |
| **3** | `risolutore_artigiano.py` | Closed-loop diagnostic orchestrator, 3 epistemic states, 2-stage external confirmation gate, and safe ZIP vault |
| **4** | `app.py` | Streamlit interactive web UI (zero nested expanders, session isolation, traceability table) |
| **4** | `api_bottega.py` | Thin headless REST API (`FastAPI` optional) with fail-closed `X-API-Key` auth and Pydantic `extra="forbid"` |

> **Nota trasparenza benchmark E2E (`--dry-run` vs `--live`):** `--dry-run` esegue una verifica deterministica offline della pipeline su una baseline strawman sintetica (non costituisce una metrica LLM live); le metriche comparative reali su modelli neurali provengono esclusivamente dall'esecuzione `--live`.

### Formal Guarantees & Boundaries

| Proprietà verificata | Ipotesi richieste | Perimetro | Test | Casi esclusi |
| :--- | :--- | :--- | :--- | :--- |
| Gerarchia aciclica `EWD196` (Livelli 0..4) | Moduli in `GERARCHIA_LIVELLI_THE` | Core `.py` | `test_gerarchia_aciclica_the_ewd196_sui_file_reali` | Script in `benchmarks/` |
| Zero segreti & stop esfiltrazioni cloud | Provider/OCR opt-in espliciti | Core `.py` + UI | `test_zero_segreti_base64_url_key_e_clean_room_nei_sorgenti`, `test_nessuna_esfiltrazione_cloud_su_ollama_timeout_o_pdf_povero_numeri` | Policy di conservazione del provider cloud scelto dall'utente |
| Isolamento RAM (`session_id`) & PG (`tenant_id`) | `session_id` / `tenant_id` distinti | 5 store RAM + PG | `test_isolamento_concorrente_ram_session_id_e_ttl_wipe`, `test_isolamento_multitenant_postgres_sql_ddl_idempotente_e_unique_composito` | Riuso volontario dello stesso ID |
| Write-Barrier bloccante (segni, unità, `Decimal`) | Cifre/unità in formato numerico | Tutti i domini | `test_write_barrier_bloccante_senza_bypass_segni_unita_liste_e_tripartizione_valori` | Numeri espressi solo in lettere |
| Router DAG 3 modalità & stati epistemici | Chiamata via `risolvi_da_artigiano` | Lettura / Verifica / Mutazione | `test_router_logico_condizionale_3_modalita_dag_zero_loop`, `test_distinzione_epistemica_errore_strumento_vs_dato_assente` | Scritture automatiche non approvate |

> **Nota RRF (`1.3`):** il peso `1.3` su `tsv_simple` favorisce il match lessicale esatto a parità di rank singolo, ma non garantisce prevalenza matematica contro due rank 1 combinati (`1.0 + 1.0 = 2.0 > 1.3`).

### 2. Full Start via Docker (or double-click `avvia_da_chiavetta.bat` on Windows)
```powershell
copy .env.example .env
docker compose up -d --build
```
The dashboard will be available at `http://localhost:8501`.

### 3. Local Python Execution
```powershell
python seed_bottega.py
python cascata_strutturata.py ispezione_moduli.py
streamlit run app.py
```

---

## License

Released under the **MIT License** (see `LICENSE`).
