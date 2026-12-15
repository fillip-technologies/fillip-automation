# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MOCK_CMS_PATH=/app/data/mock_cms.json

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .

RUN mkdir -p /app/data

# stdout stays reserved for MCP stdio; application logs go to stderr.
ENTRYPOINT ["fillip-blog-mcp"]
