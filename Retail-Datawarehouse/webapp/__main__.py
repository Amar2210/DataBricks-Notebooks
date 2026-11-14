"""Run a single-process, threaded local server; never enable debug/reload."""

import os
from urllib.parse import urlsplit

from . import create_app
from .config import ENV_FILE, Settings


def main():
    settings = Settings.from_env(os.environ, env_file=ENV_FILE)
    address = urlsplit(settings.origin)
    app = create_app(settings)
    app.run(host=address.hostname, port=address.port, debug=False, use_reloader=False,
            threaded=True, load_dotenv=False)


if __name__ == "__main__":
    main()
