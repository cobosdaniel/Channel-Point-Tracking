"""Loopback-only Analytics demo. Run from the repo with local MySQL and npm ci.

Uses a throwaway database, fake Twitch observations and a temporary Vite build.
No production module imports this script. Stop with Ctrl+C to remove the schema.
"""
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

from e2e_server import Harness, ROOT
from phase4_simulator import seed

HOST = "127.0.0.1"
PORT = 15177
ORIGIN = f"http://{HOST}:{PORT}"
UI = ROOT / "frontend" / "fwitz_channel_points"


def build(output):
    subprocess.run(
        ["node", "node_modules/vite/bin/vite.js", "build", "--outDir", str(output)],
        cwd=UI, env={**os.environ, "VITE_API_URL": ORIGIN}, check=True,
    )


def preview(harness, demo, output):
    app = harness.app
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST])
    # Only the simulator's throwaway session is installed, on a dedicated origin.
    banner = (
        '<div role="note" style="background:#332356;color:#f2eaff;text-align:center;'
        'font:600 13px/20px system-ui;padding:6px 14px">'
        'Local preview &middot; Simulated Twitch data &middot; Read only</div>'
    )
    bootstrap = '<script>localStorage.setItem("session_token",' + json.dumps(demo["token"]) + ')</script>'
    html = (output / "index.html").read_text(encoding="utf-8")
    html = html.replace("</head>", bootstrap + "</head>").replace("<body>", "<body>" + banner)
    pages = {"/", "/dashboard", "/dashboard/analytics", "/dashboard/history", "/dashboard/settings",
             "/privacy", "/terms", "/" + demo["login"]}

    @app.middleware("http")
    async def demo_only(request: Request, call_next):
        path = request.url.path
        if request.method != "GET":
            return JSONResponse({"detail": "Read-only simulated channel"}, status_code=405)
        if path in pages:
            return HTMLResponse(html, headers={"Cache-Control": "no-store"})
        if not path.startswith(("/api/", "/assets/")) and path != "/favicon.webp":
            return JSONResponse({}, status_code=404)
        return await call_next(request)

    app.mount("/", StaticFiles(directory=output))
    return app


def main():
    with tempfile.TemporaryDirectory(prefix="fwitz-demo-") as directory:
        output = Path(directory)
        build(output)
        harness = Harness()
        try:
            logging.getLogger().setLevel(logging.WARNING)
            demo = seed(harness)
            app = preview(harness, demo, output)
            print(f"Local simulated Analytics: {ORIGIN}/dashboard/analytics", flush=True)
            uvicorn.run(app, host=HOST, port=PORT, log_level="warning", access_log=False)
        finally:
            harness.close()


if __name__ == "__main__":
    main()
