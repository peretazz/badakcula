import io
import json

from app import create_app


def send_request(app, method, path, body=b"", headers=None):
    headers = headers or {}
    status_headers = {}

    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(body)),
        "CONTENT_TYPE": headers.get("CONTENT_TYPE", ""),
        "wsgi.input": io.BytesIO(body),
        "HTTP_COOKIE": headers.get("HTTP_COOKIE", ""),
    }

    def start_response(status, response_headers):
        status_headers["status"] = status
        status_headers["headers"] = dict(response_headers)

    body_chunks = app(environ, start_response)
    response_body = b"".join(body_chunks)
    return status_headers["status"], status_headers["headers"], response_body


def login(app):
    body = b"username=demo&password=secret"
    return send_request(
        app,
        "POST",
        "/login",
        body=body,
        headers={"CONTENT_TYPE": "application/x-www-form-urlencoded"},
    )


def test_login_required_for_dashboard():
    app = create_app()
    status, headers, _ = send_request(app, "GET", "/dashboard")
    assert status == "302 Found"
    assert headers["Location"] == "/login"


def test_successful_login_displays_dashboard():
    app = create_app()
    app.username = "demo"
    app.password = "secret"
    status, headers, _ = login(app)
    assert status == "302 Found"
    cookie = headers["Set-Cookie"].split(";", 1)[0]

    status, _, body = send_request(app, "GET", "/dashboard", headers={"HTTP_COOKIE": cookie})
    assert status == "200 OK"
    assert b"MiniMax AI Agent" in body


def test_chat_requires_message():
    app = create_app()
    app.username = "demo"
    app.password = "secret"
    _, headers, _ = login(app)
    cookie = headers["Set-Cookie"].split(";", 1)[0]

    status, _, body = send_request(
        app,
        "POST",
        "/api/chat",
        body=json.dumps({"message": ""}).encode("utf-8"),
        headers={
            "CONTENT_TYPE": "application/json",
            "HTTP_COOKIE": cookie,
        },
    )
    assert status == "400 Bad Request"
    assert json.loads(body)["error"] == "Message is required."
