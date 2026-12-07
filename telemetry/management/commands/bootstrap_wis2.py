"""Idempotent first-run setup: roles and (optionally) the first admin account.

    python manage.py bootstrap_wis2

Creates the ``Admin`` group used by the role-based access control. When
WIS2_ADMIN_USERNAME and WIS2_ADMIN_PASSWORD are set (e.g. in .env for the
first Docker start), also creates that admin user if it does not exist yet.
Safe to run on every start.
"""

import os

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create the Admin group and, if configured, the first admin user."

    def handle(self, *args, **options):
        group, created = Group.objects.get_or_create(name='Admin')
        self.stdout.write(f"Admin group {'created' if created else 'already present'}.")

        username = (os.environ.get('WIS2_ADMIN_USERNAME') or '').strip()
        password = os.environ.get('WIS2_ADMIN_PASSWORD') or ''
        if not username or not password:
            self.stdout.write("WIS2_ADMIN_USERNAME/PASSWORD not set: no admin user created.")
            return
        if User.objects.filter(username=username).exists():
            self.stdout.write(f"Admin user '{username}' already exists: left unchanged.")
            return
        user = User.objects.create_superuser(
            username=username,
            email=(os.environ.get('WIS2_ADMIN_EMAIL') or '').strip(),
            password=password,
        )
        user.groups.add(group)
        self.stdout.write(f"Admin user '{username}' created. Change its password after first login.")
