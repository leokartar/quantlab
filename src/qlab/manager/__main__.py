"""python -m qlab.manager [--no-browser]"""
from __future__ import annotations

import sys
import webbrowser

from qlab.datahub.settings import read_toml
from qlab.manager.api import App
from qlab.manager.server import ManagerServer
from qlab.paths import LOCAL_SETTINGS, workspace_root


def main(argv: list[str]) -> int:
    root = workspace_root()
    server = ManagerServer(App(root), read_toml(root / LOCAL_SETTINGS).get("port", 0))
    print(f"QuantLab manager: {server.url}\nPress Ctrl+C to stop.", flush=True)
    if "--no-browser" not in argv:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
