# Suchitra.ai: Q&A over the Suchitra Academy policy booklet

```bash
pip install -r requirements.txt && cp .env.example .env    # add OPENAI_API_KEY or GROQ_API_KEY, set DEBUG=true
python manage.py migrate
python manage.py ingest_document "data/Suchitra Academy Policies (REVISED).pdf"
python manage.py ask "What's the school's policy on non-vegetarian food?"   # add --show-context to see retrieval
python manage.py run_eval            # 10-question eval → eval/results.json
python manage.py test                # 52 offline tests (fake LLM, in-memory vectors)
```
There is also a Django web app (`runserver`): sign-in, a chat page with clickable citations, document upload for admins, and support tickets to staff.

**Key design decisions**
- **Retrieval, not prompt-stuffing.** Stuffing all 107 pages (~60k tokens) into every question would cost more per question and gives the model less precise grounding. The bigger reason is that retrieval gives precise citations. The booklet is 27 separate policies, each with a *Department / Policy Number* header, so the chunker splits by policy → section → chunk. Every chunk carries the policy title, policy number, section and pages.
- **Two provider setups.** OpenAI (`gpt-4o-mini` and `text-embedding-3-small`), or Groq (`openai/gpt-oss-120b`, a reasoning model run at low effort) with a local embedding model (all-MiniLM-L6-v2), because Groq has no embeddings API. Vectors from different embedding models can't be compared, so each embedding model gets its own collection, and each document records which model indexed it. If the model changes, the CLI asks you to re-index instead of quietly returning nothing.
- **Hybrid search.** Embedding search and BM25 are merged with reciprocal-rank fusion. BM25 catches exact terms like "non-vegetarian" and "moonlighting" that embeddings can blur.
- **Three layers against made-up answers.** (1) If no chunk clears the similarity threshold, the system answers "not found" and never calls the model. (2) The model (temperature 0) must return JSON with `answerable` and the source IDs it used. (3) Those IDs are checked against what was actually retrieved; an answer with no valid citation becomes "not found".
- **Status awareness.** Some of the booklet is *"Suggested Section"* text (proposals, not policy), and the Maternity Policy says *"yet to approve"*. Those chunks are tagged `suggested`/`draft`, and the answer has to say so.

**What works well:** citations to policy, number, section and page. Bad input (empty, oversized, non-text questions; wrong or corrupt files) is rejected cleanly. Provider failures give clear messages. Documents are restricted by role. The tests run offline.

**Results (Groq `openai/gpt-oss-120b` with local MiniLM embeddings):** 10/10. That's 8/8 answerable questions answered with the right citation and the required facts, 2/2 unanswerable questions correctly declined, at about 5.8 s per question. The first run scored 9/10, and two changes after it were to *the eval, not the system*. (1) Q8 failed only because the model wrote "26 weeks" with a non-breaking space; the scorer now normalises Unicode spaces and hyphens. (2) Q7: my expected answer said expulsion appears only in a suggested addition, but the system found an adopted clause I had missed (the Student ICT Use Agreement, p. 20: cyberbullying "may result in expulsion"). I corrected the expected answer. Both are noted in `eval/questions.json`. A 10/10 on 10 questions I wrote myself is weak evidence; read `eval/results.json`. The OpenAI setup hasn't been evaluated (no API credits). The scoring is strict and mechanical. An answerable question passes only if the cited policy is right **and** the required facts appear in the answer. An unanswerable question passes only if the system abstains.

**What doesn't work / limitations**
- The structure parsing relies on heuristics tuned to this booklet's layout. One mis-tag I know of: the preamble before the first suggested bullying section is tagged `adopted`. Other PDFs fall back to generic chunking.
- The source document reuses policy number `Admin/HR/2024/004` for two different policies, so citations include the title as well.
- With local embeddings, retrieval found the right policy in the top 6 for all 8 answerable eval questions (best-match similarity 0.48–0.76). But the 2 unanswerable questions also scored 0.41–0.45, because related text exists (tuition-fee *waivers* for staff children). No threshold separates them without overfitting to 10 questions, so the gate only filters off-topic questions; abstaining on near misses depends on the chat model refusing.
- The keyword scoring is only a stand-in for correctness, so read `eval/results.json`. Ten questions is too few to draw firm conclusions.
- Ingestion runs in a background thread, so a server restart mid-indexing leaves the document stuck in "processing" (re-index fixes it). BM25 is rebuilt on every query, which is fine at this scale but not for thousands of documents.

**With more time:** a larger eval set with an LLM judge alongside human review; tune the threshold and top-k against it; a real task queue for ingestion; a reranker; and answers that check across policies when two of them conflict (e.g. student vs. staff leave rules).
