FROM python:3.12-slim

ARG SELLBIRD_UPSTREAM_SHA=6b118c61ce5a855268708a26264b0288fe2ee258
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    SELLBIRD_HOME=/data \
    CLAUDE_CONFIG_DIR=/data/.claude

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git bash libatomic1 util-linux \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt
RUN git clone --filter=blob:none https://github.com/ethanplusai/sellbird.git /opt/sellbird \
    && git -C /opt/sellbird checkout --detach "$SELLBIRD_UPSTREAM_SHA"
RUN pip install --no-cache-dir -e /opt/sellbird \
    && playwright install --with-deps chromium \
    && rm -rf /root/.cache /var/lib/apt/lists/*
RUN groupadd --gid 10001 sellbird \
    && useradd --create-home --uid 10001 --gid 10001 sellbird \
    && mkdir -p /data/data /data/.claude \
    && chown -R sellbird:sellbird /data /opt/sellbird /ms-playwright
COPY turkish.js /opt/sellbird/sellbird/web/tr.js
RUN sed -i 's/<html lang="en">/<html lang="tr">/' /opt/sellbird/sellbird/web/index.html \
    && sed -i 's#<script src="/static/app.js"></script>#<script src="/static/tr.js"></script>\n<script src="/static/app.js"></script>#' /opt/sellbird/sellbird/web/index.html
COPY hosted_entrypoint.py /opt/hosted_entrypoint.py
COPY entrypoint.sh /opt/entrypoint.sh
RUN chown sellbird:sellbird /opt/hosted_entrypoint.py && chmod 755 /opt/entrypoint.sh
USER sellbird
ENV PATH="/home/sellbird/.local/bin:${PATH}"
RUN installer="$(mktemp)" \
    && curl -fsSL https://claude.ai/install.sh -o "$installer" \
    && bash "$installer" && rm "$installer"
USER root
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3).read()"
CMD ["/opt/entrypoint.sh"]
