from django.core import mail
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from assistant.models import ChatMessage, ChatSession

from .models import Ticket


class TicketTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("staff", "staff@example.com", "pw-123456789", role=User.Role.ADMIN)
        self.user = User.objects.create_user("parent", "parent@example.com", "pw-123456789")
        self.other = User.objects.create_user("other", "other@example.com", "pw-123456789")

    def create_ticket(self, **extra):
        self.client.force_login(self.user)
        return self.client.post(reverse("support:create"), {"subject": "Fees?", "description": "How much are fees?", **extra})

    def test_create_notifies_admins(self):
        response = self.create_ticket()
        ticket = Ticket.objects.get()
        self.assertRedirects(response, reverse("support:detail", args=[ticket.pk]))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["staff@example.com"])

    def test_escalation_only_attaches_own_messages(self):
        mine = ChatSession.objects.create(user=self.user)
        theirs = ChatSession.objects.create(user=self.other)
        my_msg = ChatMessage.objects.create(session=mine, role="assistant", content="Not found", status="not_found")
        their_msg = ChatMessage.objects.create(session=theirs, role="assistant", content="secret", status="answered")
        self.create_ticket(message=their_msg.pk)
        self.assertIsNone(Ticket.objects.get().related_message)
        self.create_ticket(message=my_msg.pk)
        self.assertEqual(Ticket.objects.order_by("pk").last().related_message, my_msg)

    def test_other_users_cannot_see_ticket(self):
        self.create_ticket()
        ticket = Ticket.objects.get()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("support:detail", args=[ticket.pk])).status_code, 404)

    def test_staff_reply_notifies_owner_and_moves_to_in_progress(self):
        self.create_ticket()
        ticket = Ticket.objects.get()
        mail.outbox.clear()
        self.client.force_login(self.admin)
        self.client.post(reverse("support:detail", args=[ticket.pk]), {"body": "Fees are not in the policy; see office."})
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.IN_PROGRESS)
        self.assertEqual(mail.outbox[0].to, ["parent@example.com"])

    def test_non_admin_cannot_manage_or_see_queue(self):
        self.create_ticket()
        ticket = Ticket.objects.get()
        response = self.client.post(reverse("support:manage", args=[ticket.pk]), {"status": "closed"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(reverse("support:queue")).status_code, 403)

    def test_staff_can_work_queue_and_close_any_ticket(self):
        staff = User.objects.create_user("helper", "helper@example.com", "pw-123456789", role=User.Role.STAFF)
        self.create_ticket()
        ticket = Ticket.objects.get()
        mail.outbox.clear()
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("support:queue")).status_code, 200)
        self.client.post(reverse("support:close", args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.CLOSED)
        self.assertTrue(ticket.replies.get().is_staff_reply)
        self.assertEqual(mail.outbox[0].to, ["parent@example.com"])  # requester told it was closed

    def test_staff_get_new_ticket_emails(self):
        User.objects.create_user("helper", "helper@example.com", "pw-123456789", role=User.Role.STAFF)
        self.create_ticket()
        self.assertEqual(sorted(mail.outbox[0].to), ["helper@example.com", "staff@example.com"])

    def test_other_users_cannot_close_ticket(self):
        self.create_ticket()
        ticket = Ticket.objects.get()
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse("support:close", args=[ticket.pk])).status_code, 404)

    def test_only_admins_delete_tickets(self):
        staff = User.objects.create_user("helper", "helper@example.com", "pw-123456789", role=User.Role.STAFF)
        self.create_ticket()
        ticket = Ticket.objects.get()
        self.client.force_login(staff)
        self.assertEqual(self.client.post(reverse("support:delete", args=[ticket.pk])).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post(reverse("support:delete", args=[ticket.pk]))
        self.assertFalse(Ticket.objects.exists())

    def test_ticket_numbers_are_not_shown(self):
        self.create_ticket()
        ticket = Ticket.objects.get()
        for url in (reverse("support:list"), reverse("support:detail", args=[ticket.pk])):
            page = self.client.get(url)
            self.assertContains(page, "Fees?")
            self.assertNotContains(page, f"#{ticket.pk} ")

    def test_closed_ticket_rejects_replies(self):
        self.create_ticket()
        ticket = Ticket.objects.get()
        self.client.post(reverse("support:close", args=[ticket.pk]))
        self.client.post(reverse("support:detail", args=[ticket.pk]), {"body": "one more thing"})
        self.assertEqual(ticket.replies.count(), 1)  # only the automatic "closed" note
