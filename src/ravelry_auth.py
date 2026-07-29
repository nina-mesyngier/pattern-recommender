import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlencode, urlparse, parse_qs

import requests
from requests.auth import HTTPBasicAuth
from dotenv import load_dotenv

load_dotenv()

AUTH_URL = "https://www.ravelry.com/oauth2/auth"
TOKEN_URL = "https://www.ravelry.com/oauth2/token"
API_BASE_URL = "https://api.ravelry.com"

DEFAULT_SCOPES = "offline favorites-r patternstore-lib projects-r"


class RavelryOAuth:
    def __init__(self):
        self.client_id = os.getenv("RAVELRY_CLIENT_ID")
        self.client_secret = os.getenv("RAVELRY_CLIENT_SECRET")
        self.redirect_uri = os.getenv("RAVELRY_REDIRECT_URI", "http://localhost:8080/callback")
        self.access_token = None
        self.refresh_token = None
        self._state = None

        if not self.client_id or not self.client_secret:
            raise ValueError("RAVELRY_CLIENT_ID and RAVELRY_CLIENT_SECRET must be set in .env")

    def get_authorization_url(self, scope: str = DEFAULT_SCOPES) -> str:
        self._state = secrets.token_urlsafe(16)
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "scope": scope,
            "state": self._state,
        }
        return f"{AUTH_URL}?{urlencode(params)}"

    def exchange_code_for_token(self, code: str, state: str | None = None) -> dict:
        if state is not None and state != self._state:
            raise ValueError("State mismatch — possible CSRF attack")

        response = requests.post(
            TOKEN_URL,
            auth=HTTPBasicAuth(self.client_id, self.client_secret),
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
            },
        )
        response.raise_for_status()
        tokens = response.json()
        self.access_token = tokens["access_token"]
        self.refresh_token = tokens.get("refresh_token")
        return tokens

    def refresh_access_token(self) -> dict:
        if not self.refresh_token:
            raise ValueError("No refresh token — request offline scope during authorization")

        response = requests.post(
            TOKEN_URL,
            auth=HTTPBasicAuth(self.client_id, self.client_secret),
            data={
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
            },
        )
        response.raise_for_status()
        tokens = response.json()
        self.access_token = tokens["access_token"]
        if "refresh_token" in tokens:
            self.refresh_token = tokens["refresh_token"]
        return tokens

    def get(self, endpoint: str, **kwargs) -> dict:
        if not self.access_token:
            raise ValueError("Not authenticated — run authorize() first")
        response = requests.get(
            f"{API_BASE_URL}{endpoint}",
            headers={"Authorization": f"Bearer {self.access_token}"},
            **kwargs,
        )
        response.raise_for_status()
        return response.json()

    def authorize(self, scope: str = DEFAULT_SCOPES) -> None:
        """Run the full local OAuth flow: open browser, capture callback, exchange code."""
        import webbrowser

        auth_url = self.get_authorization_url(scope)
        callback_result = {}

        class _CallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                callback_result["code"] = params.get("code", [None])[0]
                callback_result["state"] = params.get("state", [None])[0]
                callback_result["error"] = params.get("error", [None])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<h1>Authorization complete. You can close this tab.</h1>")

            def log_message(self, format, *args):
                pass  # suppress request logs

        parsed_redirect = urlparse(self.redirect_uri)
        port = parsed_redirect.port or 8080

        print(f"Opening browser for Ravelry authorization...\nIf it does not open automatically:\n{auth_url}\n")
        webbrowser.open(auth_url)

        server = HTTPServer(("localhost", port), _CallbackHandler)
        server.handle_request()  # blocks until Ravelry redirects back

        if callback_result.get("error"):
            raise RuntimeError(f"Authorization denied: {callback_result['error']}")

        code = callback_result.get("code")
        state = callback_result.get("state")
        if not code:
            raise RuntimeError("No authorization code received")

        self.exchange_code_for_token(code, state)
        print("Authorization successful.")


if __name__ == "__main__":
    client = RavelryOAuth()
    client.authorize()
    profile = client.get("/current_user.json")
    print("Logged in as:", profile.get("current_user", {}).get("username"))
