"""Run the app on a production server: `python serve.py`.

This serves plain HTTP on this computer only. Put a reverse proxy or hosting
service in front of it for HTTPS and set TRUST_PROXY=1 (see README.md).
"""

import os

from waitress import serve

from app import start_app
from config import load_env_file
from security import MAX_BODY_BYTES

if __name__ == "__main__":
    load_env_file()  # before HOST and PORT are read
    application = start_app()
    serve(
        application,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        ident=None,  # do not advertise the server software
        # The app decides which proxy headers to believe (security.py).
        clear_untrusted_proxy_headers=False,
        max_request_body_size=MAX_BODY_BYTES,
    )
