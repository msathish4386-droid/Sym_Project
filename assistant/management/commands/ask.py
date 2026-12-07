"""
Ask the policy assistant from the command line.

    python manage.py ask "What is the school's policy on non-vegetarian food?"
    python manage.py ask --json "..."            # machine-readable output
    python manage.py ask --show-context "..."    # also print what retrieval found
    python manage.py ask                         # interactive mode (follow-ups use history)

The CLI answers from every READY document (it acts as an administrator would).
"""
import json

from django.core.management.base import BaseCommand, CommandError

from assistant import rag
from assistant.llm import LLMError

STATUS_LABELS = {
    "suggested": "suggested addition, not adopted",
    "draft": "not yet approved",
}


class Command(BaseCommand):
    help = "Answer a question about the indexed school policies, with citations."

    def add_arguments(self, parser):
        parser.add_argument("question", nargs="*", help="The question (omit for interactive mode).")
        parser.add_argument("--json", action="store_true", help="Print the result as JSON.")
        parser.add_argument("--show-context", action="store_true", help="Show the retrieved chunks and scores.")

    def handle(self, *args, **options):
        try:
            problem = rag.index_problem()
        except LLMError as exc:
            raise CommandError(str(exc)) from exc
        if problem:
            raise CommandError(problem)

        question = " ".join(options["question"]).strip()
        if question:
            self._answer(question, [], options)
            return

        self.stdout.write("Suchitra policy assistant. Ask a question, or press Enter / Ctrl+C to quit.")
        history: list[dict] = []
        while True:
            try:
                question = input("\n? ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not question:
                break
            answer = self._answer(question, history, options)
            history += [{"role": "user", "content": question}, {"role": "assistant", "content": answer.text}]

    def _answer(self, question, history, options):
        answer = rag.answer_question(question, user=None, history=history)
        if options["json"]:
            self.stdout.write(json.dumps(answer.as_dict(include_context=options["show_context"]), indent=2, ensure_ascii=False))
            return answer

        style = {"answered": self.style.SUCCESS, "not_found": self.style.WARNING}.get(answer.status, self.style.ERROR)
        self.stdout.write(style(f"[{answer.status}]") + f" ({answer.latency_ms} ms)")
        self.stdout.write(answer.text)
        if answer.citations:
            self.stdout.write("\nSources:")
            for c in answer.citations:
                where = ", ".join(part for part in (c["policy_number"], f"section: {c['section']}" if c["section"] else "", c["pages"]) if part)
                note = f"  [{STATUS_LABELS[c['status']]}]" if c["status"] in STATUS_LABELS else ""
                self.stdout.write(f"  [{c['ref']}] {c['policy_title']} ({where}){note}")
        if options["show_context"]:
            self.stdout.write(f"\nRetrieval query: {answer.query}")
            for r in answer.retrieved:
                vec = f"{r.vector_score:.3f}" if r.vector_score is not None else "  -  "
                kw = f"{r.keyword_score:.2f}" if r.keyword_score is not None else " - "
                self.stdout.write(f"  vec={vec} bm25={kw}  {r.chunk.policy_title} / {r.chunk.section[:60]} ({r.chunk.pages_label})")
        return answer
