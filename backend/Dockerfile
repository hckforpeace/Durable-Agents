# syntax=docker/dockerfile:1

# One image for the API, the gateway and the worker — same code, different command. The build
# context is the repository root, not backend/: the worker launches the Node MCP servers from
# mcp-servers/, and the layout under /app has to match the relative paths in app/core/config.py.
#
# Image tags are deliberately loose (no digests) while this is a development stack; pin them
# before anything ships.

FROM node:22-slim AS mcp

# keytar and @azure/msal-node-extensions build native addons; see mcp-servers/pnpm-workspace.yaml
# for why the Microsoft side has to build at all.
RUN apt-get update && apt-get install -y --no-install-recommends \
      libsecret-1-dev python3 make g++ \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /mcp-servers
COPY mcp-servers/package.json mcp-servers/pnpm-lock.yaml mcp-servers/pnpm-workspace.yaml ./
# package-import-method=copy: pnpm hardlinks from a global store by default, and the store does not
# survive into the runtime stage.
RUN corepack enable && corepack prepare pnpm@11.3.0 --activate \
    && pnpm install --frozen-lockfile --config.package-import-method=copy


FROM python:3.12-slim AS python-deps

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev


FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates libsecret-1-0 \
    && rm -rf /var/lib/apt/lists/*

# Node itself, not a Debian one: the native addons in the mcp stage were compiled against this
# ABI and are copied rather than rebuilt.
COPY --from=mcp /usr/local/bin/node /usr/local/bin/node
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/
COPY --from=python-deps /opt/venv /opt/venv
COPY --from=mcp /mcp-servers /app/mcp-servers

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    UV_CACHE_DIR=/opt/uv-cache

# mcp-server-fetch runs through uvx, and the worker connects to every local server eagerly at boot:
# a cold resolve there is a dead worker, so the wheels are in the image cache before it starts.
RUN uv tool install --with 'mcp<2' mcp-server-fetch

# uid 1000 so the bind-mounted sandbox stays writable without a chown dance on the host.
RUN useradd --uid 1000 --create-home app \
    && mkdir -p /app/sandbox \
    && chown -R app:app /app /opt/uv-cache

COPY --chown=app:app backend /app/backend

USER app
WORKDIR /app/backend

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
