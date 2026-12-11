"""Deployment checks for a WIS2 Monitoring instance.

Run with ``python manage.py check --deploy`` (the Docker ``web`` service runs
it on every start and refuses to start on an error). They only run with
``--deploy``, so local development and the unit tests are not affected.
"""

import os

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register

PLACEHOLDER_VALUES = {
    '', 'changeme', 'change-me', 'password', 'secret', 'admin', 'test',
    'everyone', '<your-password>', '<password>',
}


def _weak_secret_key(key):
    key = key or ''
    return (
        len(key) < 50
        or len(set(key)) < 5
        or key.startswith('django-insecure')
        or key.lower() in PLACEHOLDER_VALUES
    )


@register(Tags.security, deploy=True)
def wis2_deploy_checks(app_configs, **kwargs):
    errors = []

    if _weak_secret_key(settings.SECRET_KEY):
        errors.append(Error(
            'DJANGO_SECRET_KEY is missing, too short or a placeholder.',
            hint='Generate one with: python -c "from django.core.management.utils '
                 'import get_random_secret_key; print(get_random_secret_key())"',
            id='wis2.E001',
        ))

    if settings.DEBUG:
        errors.append(Error(
            'DJANGO_DEBUG is on. Debug pages leak settings and data.',
            hint='Set DJANGO_DEBUG=False in .env for any shared or production server.',
            id='wis2.E002',
        ))

    public_hosts = [h for h in os.environ.get('DJANGO_ALLOWED_HOSTS', '').split(',') if h.strip()]
    if not public_hosts:
        errors.append(Error(
            'DJANGO_ALLOWED_HOSTS is empty: every request would be refused.',
            hint='Set it to the host name(s) users type, e.g. wis2.example.org',
            id='wis2.E003',
        ))
    elif '*' in public_hosts:
        errors.append(Warning(
            'DJANGO_ALLOWED_HOSTS contains "*".',
            hint='List the real host names instead.',
            id='wis2.W001',
        ))

    db_password = os.environ.get('DB_PASSWORD', '')
    if db_password.lower() in PLACEHOLDER_VALUES or len(db_password) < 8:
        errors.append(Error(
            'DB_PASSWORD is empty, too short (< 8) or a placeholder.',
            id='wis2.E004',
        ))

    admin_password = os.environ.get('WIS2_ADMIN_PASSWORD', '')
    if admin_password and (len(admin_password) < 12 or admin_password.lower() in PLACEHOLDER_VALUES):
        errors.append(Error(
            'WIS2_ADMIN_PASSWORD is too short (< 12 characters) or a placeholder.',
            id='wis2.E005',
        ))

    if os.environ.get('DJANGO_BEHIND_PROXY', '').lower() in ('true', '1', 'yes', 'on'):
        if not settings.CSRF_TRUSTED_ORIGINS:
            errors.append(Error(
                'DJANGO_CSRF_TRUSTED_ORIGINS is empty behind the HTTPS proxy: logins will fail.',
                hint='Set it to https://<your host>',
                id='wis2.E006',
            ))
        if not getattr(settings, 'SESSION_COOKIE_SECURE', False):
            errors.append(Warning(
                'Session cookies are not marked Secure.',
                hint='Set DJANGO_SECURE_COOKIES=true once the site is HTTPS only.',
                id='wis2.W002',
            ))

    return errors
