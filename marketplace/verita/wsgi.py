"""
WSGI entrypoint for production servers (gunicorn, uwsgi, etc.).

DJANGO_SETTINGS_MODULE is read from the environment (.env, docker-compose).
Defaults to development when unset so local `gunicorn verita.wsgi` works.
"""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "verita.settings.development")

application = get_wsgi_application()
