# DOME Copilot Local in a container. Built from the repository root:
#   docker build -f packaging/Dockerfile -t dome-copilot-local .
# Start it with packaging/docker-compose.yml, which publishes the page on 127.0.0.1 only.

FROM python:3.15-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
# The wheel is built here and installed like any other, with the MCP SDK and the keyring, so
# that `docker run -i ... dome-copilot mcp` works too. Dependencies come as wheels only, so no
# build script of a dependency runs.
RUN python -m pip wheel --no-deps --wheel-dir /dist . \
 && python -m venv /opt/venv \
 && /opt/venv/bin/pip install --only-binary :all: "$(echo /dist/*.whl)[mcp,keyring]" \
 && /opt/venv/bin/python -m compileall -q /opt/venv \
 && /opt/venv/bin/pip uninstall -y pip

FROM python:3.15-slim
# DOME_COPILOT_HOST makes the app listen on every address inside the container, which it never
# does by default. Only the port that compose publishes on 127.0.0.1 reaches it.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    HOME=/home/app \
    DOME_COPILOT_HOST=0.0.0.0 \
    DOME_COPILOT_PORT=8765
# The app installs nothing at run time.
RUN rm -rf /usr/local/lib/python3.13/site-packages/pip* /usr/local/lib/python3.13/ensurepip \
      /usr/local/bin/pip* \
 && groupadd --gid 10001 app \
 && useradd --uid 10001 --gid 10001 --home-dir /home/app --create-home --shell /usr/sbin/nologin app
COPY --from=build --chown=root:root /opt/venv /opt/venv
USER 10001:10001
WORKDIR /home/app
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=4s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import os, urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:' + os.environ.get('DOME_COPILOT_PORT', '8765') + '/health', timeout=3)"]
CMD ["dome-copilot", "serve"]
