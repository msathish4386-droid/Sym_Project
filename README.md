# Suchitra Academy policy Q&A

```bash
pip install -r requirements.txt && cp .env.example .env   # set GROQ_API_KEY
python manage.py migrate
python manage.py ingest_document "data/Suchitra Academy Policies (REVISED).pdf"
python manage.py ask "What's the school's policy on non-vegetarian food?"   # --show-context shows retrieval
python manage.py run_eval        # eval/questions.json -> eval/results.json
```

**Key design decisions**
- **Retrieval over prompt-stuffing**, for precise citations. I chunk the booklet's 27 policies by policy, then section, so answers cite policy, number, section and page.
- **Hybrid search.** Embeddings and BM25 are merged with reciprocal-rank fusion. BM25 catches exact terms like "non-vegetarian".
- **No made-up answers.** Below a similarity threshold, the answer is "not found" with no model call. The model must return JSON naming its sources, and answers citing unretrieved sources are discarded.
- **Adopted vs. proposed.** "Suggested Section" text and the unapproved Maternity Policy are tagged, and answers must flag them.
- **Models:** Groq `gpt-oss-120b` with local MiniLM embeddings.

**What works well:** the eval scored 10/10: right citations and facts on 8 answerable questions, and both unanswerable near misses declined. Bad inputs and provider failures give clear errors. Two post-run fixes (from 9/10) were to the eval: a scorer bug, and my own wrong expected answer for Q7.

**What doesn't work, and why**
- **The 10/10 proves little.** I wrote the questions and answers, and scoring checks keywords, not meaning. A wrong answer using the right words would pass.
- **"Not found" is weak on near misses.** "Grade 5 fees?" scores 0.45 against staff fee *waivers*; answerable questions start at 0.48. No threshold separates them, so only the model's refusal stops a made-up answer.
- **Section tagging uses layout heuristics.** Known error: the lead-in to a suggested bullying rule is tagged as adopted, so it could be presented as policy.
- **Multi-policy questions may lose context.** Only the top 6 passages reach the model. Q7 needed two policies and got both, but that isn't guaranteed.
- **Answers take about 6 s**, mostly the reasoning model thinking, and aren't streamed.
- **Untested:** scanned PDFs, non-English questions, and the OpenAI setup.

**With more time:** a larger eval with an LLM judge to tune the threshold and top-k; a reranker; streaming answers. The web app (chat, tickets, roles) goes beyond the brief; the CLI and eval are the core.
