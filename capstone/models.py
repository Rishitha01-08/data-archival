import uuid

from django.conf import settings
from django.db import models


class SavedAnalysis(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    result = models.JSONField()

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=("owner", "-created_at"), name="analysis_owner_date")]


class PilotQueue(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    report = models.JSONField()


class ForecastBatch(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.PositiveSmallIntegerField()
    observations = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("owner", "day"), name="unique_forecast_owner_day"),
        ]
