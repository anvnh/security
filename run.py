"""Application entry point running the pure user blog (:5000) and lab/attacker server (:5001)."""

import argparse
import threading
from werkzeug.serving import make_server
from app import create_app
from app.db import init_db
from app.browser_demo import DemoPortBusy, require_demo_blog_port
from app.config import DATABASE_PATH, DEMO_BLOG_PORT, DEMO_LAB_PORT, Config

blog_app = create_app(role="blog")
lab_app = create_app(role="lab")
# Default app exported for Flask CLI commands (init-db / reset-db)
app = blog_app


def _serve(flask_app, host: str, port: int):
    """Serve a Flask WSGI app on the specified host and port."""
    server = make_server(host, port, flask_app, threaded=True)
    server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description="Run the local Bblog lab.")
    parser.add_argument(
        "--browser-demo",
        action="store_true",
        help="Run only the presenter app and reserve port 5000 for Playwright.",
    )
    args = parser.parse_args()
    host = "127.0.0.1"

    if args.browser_demo or Config.BLOG_PORT == DEMO_BLOG_PORT:
        try:
            require_demo_blog_port()
        except DemoPortBusy as error:
            if args.browser_demo:
                parser.exit(1, f"{error}\n")
            parser.exit(1, f"Port {DEMO_BLOG_PORT} is already in use. Stop the current Bblog run first.\n")

    if args.browser_demo:
        lab_app.config.update(BLOG_PORT=DEMO_BLOG_PORT, LAB_PORT=DEMO_LAB_PORT)

    if not DATABASE_PATH.exists():
        init_db(DATABASE_PATH)

    lab_port = lab_app.config["LAB_PORT"]
    lab_app.debug = True
    print(f" * Lab Guide running on       http://{host}:{lab_port}/lab/guide")
    print(f" * Attacker C2 running on     http://{host}:{lab_port}/lab/attacker")

    if args.browser_demo:
        print(f" * Browser demo uses          http://{host}:{DEMO_BLOG_PORT}/ during tests")
        _serve(lab_app, host, lab_port)
        return

    blog_app.debug = True
    print(f" * User Blog running on       http://{host}:{Config.BLOG_PORT}/")
    lab_thread = threading.Thread(
        target=_serve,
        args=(lab_app, host, lab_port),
        daemon=True,
    )
    lab_thread.start()
    _serve(blog_app, host, Config.BLOG_PORT)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nShutting down servers...")
