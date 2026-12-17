FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data

# Run as a user with no special rights. It owns only the data directory.
RUN useradd --create-home --uid 10001 gateways \
    && mkdir /data \
    && chown gateways:gateways /data

WORKDIR /app
# constraints.txt pins every package, direct and indirect. `make lock` writes it.
COPY pyproject.toml constraints.txt README.md ./
COPY fullbook_gateways ./fullbook_gateways
RUN pip install -c constraints.txt .

USER gateways
EXPOSE 8100

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=2)"]

CMD ["uvicorn", "fullbook_gateways.app:app", "--host", "0.0.0.0", "--port", "8100"]
