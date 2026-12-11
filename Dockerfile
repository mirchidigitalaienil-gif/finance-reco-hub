# Finance Reco Hub: one image with the API and the built screens (see docs/deploy.md).

# --- screens: React build -> web/dist ---
FROM node:24-alpine AS web
WORKDIR /src/web
RUN corepack enable && corepack prepare pnpm@9.15.9 --activate
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

# --- API + matching engine ---
FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY recon-core/ recon-core/
COPY api/ api/
# The API runs from /app/api (editable) so it finds /app/web/dist and its migrations next to it.
RUN pip install ./recon-core && pip install -e ./api
COPY --from=web /src/web/dist web/dist
COPY deploy/entrypoint.sh /usr/local/bin/entrypoint.sh
WORKDIR /app/api
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
ENTRYPOINT ["entrypoint.sh"]
# 2 workers for the server's 2 CPUs; a month's run takes a few seconds inside a request.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-server-header", "--timeout-keep-alive", "30"]
