FROM python:3.12-slim AS base

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --system --no-create-home mcp

# The tests, run by docker-compose.test.yml against a real Reknir
FROM base AS test
RUN pip install --no-cache-dir ".[dev]"
COPY tests ./tests
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

FROM base
USER mcp
ENV PYTHONUNBUFFERED=1 MCP_HOST=0.0.0.0 MCP_PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"]
CMD ["reknir-mcp", "--http"]
