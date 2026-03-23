# MiniMax AI Dashboard

A polished Python web app with a secure login gate and a protected AI dashboard that proxies prompts to a MiniMax agent running in Docker on port `10000`.

## Features

- Login gate before users can access the dashboard.
- Sophisticated glassmorphism interface for an AI operator experience.
- Chat console that sends prompts to a configurable MiniMax endpoint.
- Session-based authentication with environment-configurable credentials.
- Zero third-party runtime dependencies: the app uses only the Python standard library.
- Simple test suite covering login protection and API validation.

## Quick start

```bash
export APP_SECRET_KEY='replace-this-secret'
export APP_USERNAME='admin'
export APP_PASSWORD='strong-password'
export MINIMAX_TOKEN='your-minimax-token'
export MINIMAX_AGENT_URL='http://localhost:10000/v1/chat/completions'
python3 app.py
```

Then open `http://localhost:5000`.

## MiniMax configuration

The dashboard sends JSON in an OpenAI-style chat shape by default:

```json
{
  "model": "MiniMax-Agent",
  "messages": [
    {"role": "user", "content": "Hello"}
  ],
  "stream": false
}
```

If your Dockerized MiniMax agent expects a different URL, set `MINIMAX_AGENT_URL` accordingly. The app tries to read the assistant response from common fields such as `choices[0].message.content`, `reply`, `output`, and `response`.

## Credentials

Default credentials are intentionally simple for local development only:

- Username: `admin`
- Password: `admin123`

Set `APP_USERNAME`, `APP_PASSWORD`, and `APP_SECRET_KEY` before deploying anywhere real.

## Tests

```bash
python3 -m pytest
```
