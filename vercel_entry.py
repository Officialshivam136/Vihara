"""The app as Vercel runs it. Settings come from the Vercel project's environment
variables (see DEPLOY.md); no .env file is uploaded.
"""

import os

# Vercel puts one HTTPS proxy in front of the app. This also switches on the
# checks an online app must pass: database login, domain name, privacy contact
# and phone check.
os.environ.setdefault("TRUST_PROXY", "1")

from app import create_app

app = create_app()
