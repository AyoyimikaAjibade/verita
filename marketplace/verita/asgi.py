"""
ASGI entrypoint for async servers (uvicorn, daphne, etc.).
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "verita.settings.development")

application = get_asgi_application()
