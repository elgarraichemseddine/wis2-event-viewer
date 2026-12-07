from django.conf import settings

from .views import _is_admin


def admin_panel(request):
    return {'is_admin': _is_admin(request.user)}


def branding(request):
    """Per-deployment branding (organisation name and logos), set in .env."""
    return {
        'branding': {
            'org_name': settings.ORG_NAME,
            'org_logo': settings.ORG_LOGO,
            'login_background': settings.LOGIN_BACKGROUND,
        }
    }
