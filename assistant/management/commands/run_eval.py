"""
Run the eval set against the live pipeline and score it.

    python manage.py run_eval [--file eval/questions.json] [--out eval/results.json]

Scoring is deliberately strict and mechanical, so it can't flatter the system:
  answerable questions   PASS only if status == answered AND a cited policy is one of
                         the expected policies AND every required fact pattern appears
  unanswerable questions PASS only if the system abstains (status == not_found)
Keyword patterns are a crude proxy for correctness, so every answer is written to the
results file for a human to read; the summary reports each criterion separately.
"""
import json
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from assistant import rag
from assistant.llm import LLMError, get_llm


def score(case: dict, answer: rag.Answer) -> dict:
    status_ok = answer.status == case["expected_status"]
    if case["expected_status"] != "answered":
        return {"status_ok": status_ok, "citation_ok": None, "facts_ok": None, "missing": [], "passed": status_ok}

    cited = {c["policy_title"] for c in answer.citations}
    citation_ok = bool(cited & set(case["expected_policies"]))
    # Models emit non-breaking spaces ("26 weeks") and Unicode hyphens ("stand‑down").
    text = re.sub(r"[‐-―]", "-", re.sub(r"\s", " ", answer.text))
    missing = [
        group for group in case["must_include"]
        if not any(re.search(pattern, text, re.IGNORECASE) for pattern in group)
    ]
    facts_ok = not missing
    return {
        "status_ok": status_ok,
        "citation_ok": citation_ok,
        "facts_ok": facts_ok,
        "missing": missing,
        "passed": status_ok and citation_ok and facts_ok,
    }


class Command(BaseCommand):
    help = "Run the evaluation questions and report how the assistant did."

    def add_arguments(self, parser):
        parser.add_argument("--file", default=str(settings.BASE_DIR / "eval" / "questions.json"))
        parser.add_argument("--out", default=str(settings.BASE_DIR / "eval" / "results.json"))
        parser.add_argument("--only", nargs="*", help="Run only these question ids, e.g. Q3 Q7.")

    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.exists():
            raise CommandError(f"Eval file not found: {path}")
        cases = json.loads(path.read_text(encoding="utf-8"))
        if options["only"]:
            cases = [c for c in cases if c["id"] in set(options["only"])]
        self._preflight()

        results = []
        for case in cases:
            answer = rag.answer_question(case["question"])
            verdict = score(case, answer)
            results.append({
                **{k: case[k] for k in ("id", "difficulty", "question", "expected_status", "expected_answer")},
                "status": answer.status,
                "answer": answer.text,
                "cited_policies": [f"{c['policy_title']} / {c['section']} ({c['pages']})" for c in answer.citations],
                "retrieved": [f"{r.chunk.policy_title} / {r.chunk.section[:50]} vec={r.vector_score}" for r in answer.retrieved],
                "latency_ms": answer.latency_ms,
                **verdict,
            })
            mark = self.style.SUCCESS("PASS") if verdict["passed"] else self.style.ERROR("FAIL")
            detail = "" if verdict["passed"] else self._why(case, answer, verdict)
            self.stdout.write(f"{mark} {case['id']:<4} {case['difficulty']:<12} {case['question'][:62]:<62} {detail}")

        Path(options["out"]).write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        self._summary(results)
        self.stdout.write(f"\nFull answers written to {options['out']} - read them; keyword scoring is only a proxy.")

    def _preflight(self) -> None:
        """Fail once, clearly, on setup problems instead of reporting ten misleading FAILs."""
        try:
            problem = rag.index_problem()
            if problem:
                raise CommandError(f"Nothing to evaluate. {problem}")
            llm = get_llm()
            llm.embed(["connectivity check"])
            llm.complete_json('Reply with JSON: {"ok": true}', [{"role": "user", "content": "ping"}], max_tokens=50)
        except LLMError as exc:
            raise CommandError(f"The model provider is not usable, so the eval was not run: {exc}") from exc
        self.stdout.write(f"Chat: {llm.chat.name} | embeddings: {llm.embedding_signature} | threshold: {llm.similarity_threshold}")

    @staticmethod
    def _why(case, answer, verdict) -> str:
        reasons = []
        if not verdict["status_ok"]:
            reasons.append(f"status={answer.status}")
        if verdict["citation_ok"] is False:
            reasons.append("wrong/missing citation")
        if verdict["missing"]:
            reasons.append(f"missing {verdict['missing']}")
        return "(" + "; ".join(reasons) + ")"

    def _summary(self, results):
        total = len(results)
        passed = sum(r["passed"] for r in results)
        answerable = [r for r in results if r["expected_status"] == "answered"]
        unanswerable = [r for r in results if r["expected_status"] != "answered"]
        avg_latency = sum(r["latency_ms"] for r in results) // max(total, 1)

        def pct(n, d):
            return f"{n}/{d}" + (f" ({100 * n // d}%)" if d else "")

        self.stdout.write("\nSummary")
        self.stdout.write(f"  Overall pass            {pct(passed, total)}")
        self.stdout.write(f"  Answerable: answered    {pct(sum(r['status_ok'] for r in answerable), len(answerable))}")
        self.stdout.write(f"  Answerable: right cite  {pct(sum(bool(r['citation_ok']) for r in answerable), len(answerable))}")
        self.stdout.write(f"  Answerable: facts found {pct(sum(bool(r['facts_ok']) for r in answerable), len(answerable))}")
        self.stdout.write(f"  Unanswerable: abstained {pct(sum(r['status_ok'] for r in unanswerable), len(unanswerable))}")
        self.stdout.write(f"  Average latency         {avg_latency} ms")
