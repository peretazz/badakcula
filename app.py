import json
import mimetypes
import os
import secrets
from dataclasses import dataclass
from http import cookies
from pathlib import Path
from typing import Any
from urllib import error, parse, request as urllib_request

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"


@dataclass
class Response:
    body: bytes
    status: str = "200 OK"
    content_type: str = "text/html; charset=utf-8"
    headers: list[tuple[str, str]] | None = None

    def as_wsgi(self, start_response):
        headers = [("Content-Type", self.content_type)]
        if self.headers:
            headers.extend(self.headers)
        start_response(self.status, headers)
        return [self.body]


class MiniMaxDashboardApp:
    def __init__(self):
        self.secret_key = os.getenv("APP_SECRET_KEY", "change-me-in-production")
        self.username = os.getenv("APP_USERNAME", "admin")
        self.password = os.getenv("APP_PASSWORD", "admin123")
        self.agent_url = os.getenv(
            "MINIMAX_AGENT_URL", "http://localhost:10000/v1/chat/completions"
        )
        self.api_key = os.getenv("MINIMAX_API_KEY") or os.getenv("MINIMAX_TOKEN", "")
        self.model = os.getenv("MINIMAX_MODEL", "MiniMax-Agent")
        self.request_timeout = float(os.getenv("REQUEST_TIMEOUT", "60"))
        self.sessions: dict[str, str] = {}

    def __call__(self, environ, start_response):
        method = environ["REQUEST_METHOD"].upper()
        path = environ.get("PATH_INFO", "/")

        if path.startswith("/static/"):
            return self.serve_static(path).as_wsgi(start_response)

        if method == "GET" and path == "/":
            return self.redirect("/dashboard" if self.is_authenticated(environ) else "/login").as_wsgi(start_response)
        if path == "/login":
            if method == "GET":
                return self.render_login().as_wsgi(start_response)
            if method == "POST":
                return self.handle_login(environ).as_wsgi(start_response)
        if path == "/logout" and method == "POST":
            return self.handle_logout(environ).as_wsgi(start_response)
        if path == "/dashboard" and method == "GET":
            return self.render_dashboard(environ).as_wsgi(start_response)
        if path == "/api/chat" and method == "POST":
            return self.handle_chat(environ).as_wsgi(start_response)

        return self.json_response({"error": "Not found"}, status="404 Not Found").as_wsgi(start_response)

    def is_authenticated(self, environ) -> bool:
        session_id = self.get_session_id(environ)
        return bool(session_id and session_id in self.sessions)

    def get_session_id(self, environ) -> str | None:
        raw_cookie = environ.get("HTTP_COOKIE", "")
        if not raw_cookie:
            return None
        jar = cookies.SimpleCookie()
        jar.load(raw_cookie)
        if "session_id" not in jar:
            return None
        return jar["session_id"].value

    def read_body(self, environ) -> bytes:
        length = int(environ.get("CONTENT_LENGTH") or 0)
        return environ["wsgi.input"].read(length) if length else b""

    def handle_login(self, environ) -> Response:
        form = parse.parse_qs(self.read_body(environ).decode("utf-8"))
        username = form.get("username", [""])[0]
        password = form.get("password", [""])[0]

        if username == self.username and password == self.password:
            session_id = secrets.token_hex(24)
            self.sessions[session_id] = username
            return self.redirect(
                "/dashboard",
                headers=[(
                    "Set-Cookie",
                    f"session_id={session_id}; HttpOnly; Path=/; SameSite=Lax",
                )],
            )

        return self.render_login("Invalid username or password.", status="401 Unauthorized")

    def handle_logout(self, environ) -> Response:
        session_id = self.get_session_id(environ)
        if session_id:
            self.sessions.pop(session_id, None)
        return self.redirect(
            "/login",
            headers=[("Set-Cookie", "session_id=; Max-Age=0; Path=/; SameSite=Lax")],
        )

    def render_login(self, error_message: str = "", status: str = "200 OK") -> Response:
        error_block = f'<div class="alert">{self.escape(error_message)}</div>' if error_message else ""
        html = self.render_template(
            "login.html",
            error_block=error_block,
        )
        return Response(html.encode("utf-8"), status=status)

    def render_dashboard(self, environ) -> Response:
        if not self.is_authenticated(environ):
            return self.redirect("/login")

        session_id = self.get_session_id(environ)
        username = self.sessions.get(session_id, "Operator")
        html = self.render_template(
            "dashboard.html",
            username=self.escape(username),
            minimax_url=self.escape(self.agent_url),
            minimax_model=self.escape(self.model),
        )
        return Response(html.encode("utf-8"))

    def handle_chat(self, environ) -> Response:
        if not self.is_authenticated(environ):
            return self.json_response({"error": "Unauthorized"}, status="401 Unauthorized")

        try:
            payload = json.loads(self.read_body(environ).decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return self.json_response({"error": "Invalid JSON body."}, status="400 Bad Request")

        message = (payload.get("message") or "").strip()
        history = payload.get("history") or []

        if not message:
            return self.json_response({"error": "Message is required."}, status="400 Bad Request")

        outgoing_messages = self.normalize_history(history)
        outgoing_messages.append({"role": "user", "content": message})
        minimax_payload = {
            "model": self.model,
            "messages": outgoing_messages,
            "stream": False,
        }

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib_request.Request(
            self.agent_url,
            data=json.dumps(minimax_payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        try:
            with urllib_request.urlopen(req, timeout=self.request_timeout) as response:
                raw = response.read().decode("utf-8")
        except error.URLError as exc:
            return self.json_response(
                {
                    "error": "Could not reach the MiniMax agent.",
                    "details": str(exc),
                },
                status="502 Bad Gateway",
            )

        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            return self.json_response(
                {
                    "error": "MiniMax agent did not return valid JSON.",
                    "raw": raw,
                },
                status="502 Bad Gateway",
            )

        reply = self.extract_reply(body)
        if not reply:
            return self.json_response(
                {
                    "error": "MiniMax agent response format was not recognized.",
                    "raw": body,
                },
                status="502 Bad Gateway",
            )

        return self.json_response({"reply": reply, "raw": body})

    def normalize_history(self, history: list[dict[str, Any]]) -> list[dict[str, str]]:
        normalized: list[dict[str, str]] = []
        for item in history:
            role = item.get("role")
            content = item.get("content")
            if role in {"user", "assistant", "system"} and isinstance(content, str) and content.strip():
                normalized.append({"role": role, "content": content.strip()})
        return normalized

    def extract_reply(self, payload: dict[str, Any]) -> str:
        choices = payload.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0] or {}
            message = first.get("message") or {}
            content = message.get("content")
            if isinstance(content, str):
                return content.strip()

        direct = payload.get("reply") or payload.get("output") or payload.get("response")
        if isinstance(direct, str):
            return direct.strip()

        data = payload.get("data")
        if isinstance(data, dict):
            for key in ("reply", "output", "response", "content"):
                value = data.get(key)
                if isinstance(value, str):
                    return value.strip()

        return ""

    def serve_static(self, path: str) -> Response:
        file_path = (STATIC_DIR / path.removeprefix("/static/")).resolve()
        if not str(file_path).startswith(str(STATIC_DIR.resolve())) or not file_path.exists():
            return Response(b"Not found", status="404 Not Found", content_type="text/plain; charset=utf-8")
        mime_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        return Response(file_path.read_bytes(), content_type=mime_type)

    def render_template(self, template_name: str, **context: str) -> str:
        template = (TEMPLATE_DIR / template_name).read_text()
        for key, value in context.items():
            template = template.replace(f"{{{{{key}}}}}", value)
        return template

    def redirect(self, location: str, headers: list[tuple[str, str]] | None = None) -> Response:
        combined_headers = [("Location", location)]
        if headers:
            combined_headers.extend(headers)
        return Response(b"", status="302 Found", headers=combined_headers, content_type="text/plain; charset=utf-8")

    def json_response(self, payload: dict[str, Any], status: str = "200 OK") -> Response:
        return Response(json.dumps(payload).encode("utf-8"), status=status, content_type="application/json; charset=utf-8")

    @staticmethod
    def escape(value: str) -> str:
        return (
            value.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )


def create_app() -> MiniMaxDashboardApp:
    return MiniMaxDashboardApp()


app = create_app()


if __name__ == "__main__":
    from wsgiref.simple_server import make_server

    port = int(os.getenv("PORT", "5000"))
    with make_server("0.0.0.0", port, app) as server:
        print(f"MiniMax dashboard running at http://0.0.0.0:{port}")
        server.serve_forever()
