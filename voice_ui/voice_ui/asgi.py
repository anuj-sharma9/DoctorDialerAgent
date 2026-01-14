"""
ASGI config for voice_ui project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/asgi/
"""

import os
import sys
from pathlib import Path

from django.core.asgi import get_asgi_application

# Add project root (TwilioVoiceAgent/) to sys.path for imports like `dialer`.
root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.append(str(root_dir))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "voice_ui.settings")

application = get_asgi_application()
