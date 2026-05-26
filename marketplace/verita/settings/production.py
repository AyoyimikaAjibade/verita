"""
Production settings — shared config from base, production-only overrides.
"""
from .base import *  # noqa: F403, F401

DEBUG = False

# Production should not run Celery tasks inline
CELERY_TASK_ALWAYS_EAGER = False
CELERY_TASK_EAGER_PROPAGATES = False
