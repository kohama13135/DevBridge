#!/usr/bin/env python3
"""Local loopback OAuth helper to obtain/rotate a Google Drive Refresh Token and optionally sync GitHub Secrets."""

from __future__ import annotations

import argparse
import http.server
import json
import os
import secrets
import subprocess
import sys
import urllib.parse
import urllib.request
import webbrowser

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"


def build_auth_url(client_id: str, redirect_uri: str, *, state: str = "", scope: str = DRIVE_SCOPE) -> str:
    query = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scope,
        "access_type": "offline",
        "prompt": "consent",
    }
    if state:
        query["state"] = state
    return f"{AUTH_URL}?{urllib.parse.urlencode(query)}"


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str) -> dict[str, object]:
    payload = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }).encode("utf-8")
    req = urllib.request.Request(TOKEN_URL, data=payload, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


def sync_github_secret(repos: list[str], refresh_token: str) -> None:
    for repo in repos:
        subprocess.run(
            ["gh", "secret", "set", "GDRIVE_REFRESH_TOKEN", "--repo", repo, "--body", refresh_token],
            check=True,
        )
        print(f"updated GDRIVE_REFRESH_TOKEN on {repo}")


def capture_auth_code(port: int, *, expected_state: str = "", timeout_sec: float = 180.0) -> str:
    captured: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            state_ok = not expected_state or qs.get("state", [""])[0] == expected_state
            if "code" in qs and state_ok:
                captured["code"] = qs["code"][0]
                body = b"<h1>DevBridge OAuth complete</h1><p>You can close this tab.</p>"
                self.send_response(200)
            else:
                captured["error"] = "state_mismatch" if not state_ok else qs.get("error", ["missing_code"])[0]
                body = b"<h1>DevBridge OAuth failed</h1>"
                self.send_response(400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *_args: object) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = timeout_sec
    try:
        server.handle_request()
    finally:
        server.server_close()

    if "code" not in captured:
        raise RuntimeError(f"OAuth callback error: {captured.get('error', 'timeout')}")
    return captured["code"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Obtain/rotate GDRIVE_REFRESH_TOKEN via local OAuth loopback.")
    parser.add_argument("--client-id", default=os.environ.get("GDRIVE_CLIENT_ID"), help="OAuth Client ID (or env GDRIVE_CLIENT_ID)")
    parser.add_argument("--client-secret", default=os.environ.get("GDRIVE_CLIENT_SECRET"), help="OAuth Client Secret (or env GDRIVE_CLIENT_SECRET)")
    parser.add_argument("--port", type=int, default=8765, help="Local loopback port (default: 8765)")
    parser.add_argument("--repos", help="Comma-separated owner/repo list to update GDRIVE_REFRESH_TOKEN via gh secret set")
    parser.add_argument("--no-browser", action="store_true", help="Print auth URL without opening browser")
    args = parser.parse_args()

    if not args.client_id or not args.client_secret:
        print("error: --client-id and --client-secret (or GDRIVE_CLIENT_ID/GDRIVE_CLIENT_SECRET env vars) are required", file=sys.stderr)
        return 1

    redirect_uri = f"http://127.0.0.1:{args.port}/callback"
    state = secrets.token_urlsafe(16)
    url = build_auth_url(args.client_id, redirect_uri, state=state)
    print(f"Open this URL to authorize:\n{url}\n")
    if not args.no_browser:
        webbrowser.open(url)

    try:
        code = capture_auth_code(args.port, expected_state=state)
        token_data = exchange_code(args.client_id, args.client_secret, code, redirect_uri)
        refresh_token = str(token_data.get("refresh_token") or "")
        if not refresh_token:
            raise RuntimeError("No refresh_token returned. Revoke app access or ensure prompt=consent.")
        if args.repos:
            repos = [r.strip() for r in args.repos.split(",") if r.strip()]
            sync_github_secret(repos, refresh_token)
        else:
            print(f"GDRIVE_REFRESH_TOKEN={refresh_token}")
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
