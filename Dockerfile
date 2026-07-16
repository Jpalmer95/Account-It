FROM python:3.12-slim

RUN pip install --no-cache-dir beancount fava pyyaml

WORKDIR /books
COPY . /books

# Fava has no built-in auth — MUST be deployed behind auth.
# Option A (recommended): reverse-proxy basicauth (Coolify/Traefik/Caddy).
# Option B: Tailscale-only (bind to tailnet, no public route).
EXPOSE 5000
CMD ["fava", "--host", "0.0.0.0", "--port", "5000", "main.beancount"]
