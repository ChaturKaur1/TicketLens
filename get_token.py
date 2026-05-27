#!/usr/bin/env python3
"""
TicketLens — Glean OAuth Token Generator
Runs the full OAuth 2.1 PKCE flow via Okta, captures access + refresh tokens,
and writes them to .env automatically.

Usage:
    python get_token.py

Requirements:
    pip install httpx
"""
import asyncio, base64, hashlib, secrets, urllib.parse, webbrowser, os, re
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
import httpx

GLEAN    = "https://redis-be.glean.com"
PORT     = 8914
CALLBACK = f"http://localhost:{PORT}/callback"
SCOPES   = "search chat"           # lowercase per updated Glean OAuth spec
_code    = {}

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        global _code
        _code = {k: v[0] for k, v in urllib.parse.parse_qs(
            urllib.parse.urlparse(self.path).query).items()}
        self.send_response(200); self.end_headers()
        self.wfile.write(b"<h2>Done! You can close this tab and return to your terminal.</h2>")
    def log_message(self, *a): pass

async def main():
    v  = secrets.token_urlsafe(64)[:128]
    ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    st = secrets.token_urlsafe(16)

    print("\n── TicketLens: Glean Token Generator ──────────────────────")
    print("Connecting to Glean...")

    async with httpx.AsyncClient(timeout=30) as c:
        # Updated discovery endpoint (oauth-authorization-server, not openid-configuration)
        disco = (await c.get(f"{GLEAN}/.well-known/oauth-authorization-server")).json()

        reg = (await c.post(disco["registration_endpoint"], json={
            "client_name":                "ticketlens",
            "redirect_uris":              [CALLBACK],
            "token_endpoint_auth_method": "none",
            "grant_types":                ["authorization_code", "refresh_token"],
            "response_types":             ["code"],
        })).json()

        url = disco["authorization_endpoint"] + "?" + urllib.parse.urlencode({
            "client_id":             reg["client_id"],
            "response_type":         "code",
            "redirect_uri":          CALLBACK,
            "scope":                 SCOPES,
            "state":                 st,
            "code_challenge":        ch,
            "code_challenge_method": "S256",
        })

        srv = HTTPServer(("localhost", PORT), Handler)
        t   = Thread(target=srv.handle_request)
        t.start()
        webbrowser.open(url)
        print("Opening browser for Okta login...")
        t.join()
        srv.server_close()

        tok = (await c.post(disco["token_endpoint"], data={
            "grant_type":    "authorization_code",
            "code":          _code["code"],
            "redirect_uri":  CALLBACK,
            "client_id":     reg["client_id"],
            "code_verifier": v,
        })).json()

    access_token  = tok.get("access_token",  "")
    refresh_token = tok.get("refresh_token", "")
    expires_in    = tok.get("expires_in", 3600)
    client_id     = reg["client_id"]
    token_endpoint = disco["token_endpoint"]

    print(f"\n✅ Access token received! Expires in {expires_in // 60} minutes.")
    if refresh_token:
        print(f"✅ Refresh token received — app will auto-refresh silently.")
    else:
        print(f"⚠️  No refresh token returned — you'll need to re-run this script when token expires.")

    # Write all token data to .env
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(env_path):
        with open(env_path, "r") as f:
            env = f.read()

        def set_env(content, key, value):
            if f"{key}=" in content:
                return re.sub(rf"^{key}=.*", f"{key}={value}", content, flags=re.MULTILINE)
            return content + f"\n{key}={value}"

        env = set_env(env, "GLEAN_API_TOKEN",     access_token)
        env = set_env(env, "GLEAN_REFRESH_TOKEN",  refresh_token)
        env = set_env(env, "GLEAN_CLIENT_ID",      client_id)
        env = set_env(env, "GLEAN_TOKEN_ENDPOINT", token_endpoint)

        with open(env_path, "w") as f:
            f.write(env)

        print(f"✅ All tokens written to .env")
        print("\nYou can now run:  python backend/app.py")
    else:
        print(f"\n⚠️  No .env file found. Create one and add:")
        print(f"GLEAN_API_TOKEN={access_token}")
        print(f"GLEAN_REFRESH_TOKEN={refresh_token}")
        print(f"GLEAN_CLIENT_ID={client_id}")
        print(f"GLEAN_TOKEN_ENDPOINT={token_endpoint}")

    print("───────────────────────────────────────────────────────────\n")

asyncio.run(main())
