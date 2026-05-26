import os
from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "verita.settings.development")

app = Celery("verita")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.task_routes = {
    "tasks.scoring.*": {"queue": "scoring"},
    "tasks.marketplace.*": {"queue": "matching"},
    "tasks.accounts.*": {"queue": "default"},
}
