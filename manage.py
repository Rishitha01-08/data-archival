"""Run Archival Lab's database migrations and Django commands."""

import os
import sys

from django.core.management import execute_from_command_line


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "capstone.settings")
    execute_from_command_line(sys.argv)
