from django.conf import settings
from django.db import models


class ChatSession(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_sessions")
    title = models.CharField(max_length=120, default="New conversation")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return self.title

    def history(self, limit: int) -> list[dict]:
        """Recent turns as {role, content}, oldest first (used to condense follow-ups)."""
        recent = list(self.messages.order_by("-created_at", "-pk")[:limit])
        return [{"role": m.role, "content": m.content} for m in reversed(recent)]


class ChatMessage(models.Model):
    class Role(models.TextChoices):
        USER = "user", "User"
        ASSISTANT = "assistant", "Assistant"

    class Feedback(models.TextChoices):
        UP = "up", "Helpful"
        DOWN = "down", "Not helpful"

    session = models.ForeignKey(ChatSession, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField()
    status = models.CharField(max_length=12, blank=True)  # answered / not_found / rejected / error
    citations = models.JSONField(default=list, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    feedback = models.CharField(max_length=4, choices=Feedback.choices, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self) -> str:
        return f"{self.role}: {self.content[:50]}"

    def as_dict(self) -> dict:
        return {
            "id": self.pk,
            "role": self.role,
            "content": self.content,
            "status": self.status,
            "citations": self.citations,
            "feedback": self.feedback,
            "created_at": self.created_at.isoformat(),
        }
