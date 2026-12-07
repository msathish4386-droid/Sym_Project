"""Shared test helpers (imported by several apps' tests)."""
import shutil
import tempfile

from django.test import TestCase, override_settings

from assistant.llm import get_llm
from documents import services
from documents.vectorstore import get_vector_store

SAMPLE_POLICIES = """Foreword
Welcome to the policy booklet.
Student Code of Conduct
Department Name: Human Resource
Policy Number: Admin/ 2024/003
Attendance:
- 85% attendance is compulsory for every student.
- For absences exceeding two days, a written application must be sent to the Principal.
Bus Behavior:
- The driver will wait for only 3 minutes at the pick-up point.
Suggested Section:
Consequences for Severe or Repeated Bullying
In extreme cases, expulsion from the school if bullying is repeated despite multiple warnings.
Document Details:
Document Approver: Head of School
Food and Hygiene Policy
Department Name: Operations
Policy Number: Admin/Operations/F&B/2024/001
Policy for Serving Non-Vegetarian Food:
Non-vegetarian food is not served to children during lunch or snacks.
Maternity Policy
Department Name: Human Resource
Policy Number: Admin/HR/2024/015
Leave Duration
Duration: 26 weeks of maternity leave for the first two child births with full salary.
Document Details:
Document Approver: School Core Team (yet to approve)
"""


class IsolatedStorageTestCase(TestCase):
    """Temp MEDIA_ROOT, a fresh in-memory vector store and the fake LLM for every test."""

    def setUp(self):
        super().setUp()
        self._media = tempfile.mkdtemp()
        self._override = override_settings(MEDIA_ROOT=self._media)
        self._override.enable()
        get_vector_store.cache_clear()
        get_llm.cache_clear()

    def tearDown(self):
        self._override.disable()
        shutil.rmtree(self._media, ignore_errors=True)
        get_vector_store.cache_clear()
        super().tearDown()

    def ingest(self, text: str = SAMPLE_POLICIES, name: str = "policies.txt", **kwargs):
        document = services.create_document(name=name, data=text.encode(), **kwargs)
        return services.process_document(document.pk)
