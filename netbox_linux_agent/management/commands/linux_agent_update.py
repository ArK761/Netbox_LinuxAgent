"""The last step of the install command: the database and the line in local_requirements.txt (owner, 0.9.34)."""
from django.core.management import call_command
from django.core.management.base import BaseCommand

from ...version import REQUIREMENTS_FILE, requirements_line, requirements_write


class Command(BaseCommand):
    help = "Prepares the database for this version of the plugin and writes its line into " + REQUIREMENTS_FILE

    def handle(self, *args, **options):
        call_command("migrate", "netbox_linux_agent")
        try:
            changed = requirements_write()
        except (OSError, ValueError) as e:  # NetBox must be restarted anyway, the page then shows what to correct
            self.stderr.write(f"{REQUIREMENTS_FILE} was not changed: {e}")
            return
        self.stdout.write(f"{REQUIREMENTS_FILE}: {'written' if changed else 'is right'}: {requirements_line()}")
