"""Loopback service for the Windows shell or the browser launcher."""
import os
import sys
import threading
from pathlib import Path


def main():
    browser = sys.argv[1:] == ["--browser"]
    if browser:
        key = None
    else:
        key = os.environ.pop("ZHIYE_KEY")
        if not key:
            raise ValueError("Missing desktop key")
    import uvicorn
    from app import create_app

    class DesktopServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if not self.started:
                return
            port = self.servers[0].sockets[0].getsockname()[1]
            if browser:
                import webbrowser
                url = f"http://127.0.0.1:{port}/"
                print(f"Open {url}  |  Stop: Ctrl+C", flush=True)
                webbrowser.open(url)
            else:
                print(f"READY {port}", flush=True)

    app = create_app(Path(os.getenv("ZHIYE_DATA", "data/core")),
                     os.getenv("ZHIYE_LOCAL") == "1", desktop_key=key)
    server = DesktopServer(uvicorn.Config(
        app, host="127.0.0.1", port=0, proxy_headers=False, access_log=False,
        ws="none", timeout_graceful_shutdown=2,
    ))
    if not browser:
        def wait_for_parent():
            # EOF also covers an unexpected parent exit.
            sys.stdin.buffer.readline()
            server.should_exit = True
            threading.Timer(6, lambda: os._exit(0)).start()
        threading.Thread(target=wait_for_parent, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
