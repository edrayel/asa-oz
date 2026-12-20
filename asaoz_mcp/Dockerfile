FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml ./
COPY asaoz_mcp ./asaoz_mcp
RUN pip install --no-cache-dir .

ENV ASAOZ_MCP_TRANSPORT=streamable-http
ENV FASTMCP_HOST=0.0.0.0
ENV FASTMCP_PORT=8000

EXPOSE 8000
CMD ["asaoz-mcp"]
