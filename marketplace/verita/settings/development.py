"""
Development settings.

All shared Django configuration lives in base.py (database, WSGI, apps,
REST framework, etc.). This module imports that baseline and applies
overrides for local development only.

Entry points that load this module:
  - manage.py (default DJANGO_SETTINGS_MODULE)
  - pytest.ini
  - verita/celery.py
  - .env (DJANGO_SETTINGS_MODULE)
"""
from .base import *  # noqa: F403, F401

DEBUG = True

INSTALLED_APPS += ["django_extensions"]  # noqa: F405

# In dev, use synchronous task execution so tests don't need a broker
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {message}",
            "style": "{",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django.db.backends": {
            "handlers": ["console"],
            "level": "WARNING",  # Set to DEBUG to see all SQL queries
        },
        "apps": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
    },
}
