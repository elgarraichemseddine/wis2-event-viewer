from django.apps import AppConfig


class TelemetryConfig(AppConfig):
    name = 'telemetry'

    def ready(self):
        from . import checks  # noqa: F401  (registers the deployment checks)
