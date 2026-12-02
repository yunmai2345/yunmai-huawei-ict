FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    YUNMAI_HOST=0.0.0.0 \
    YUNMAI_PORT=8080 \
    YUNMAI_MIGRATE_ON_START=false

WORKDIR /app

COPY requirements-real.txt /app/requirements-real.txt
RUN python -m pip install --no-cache-dir --disable-pip-version-check \
    -r /app/requirements-real.txt

COPY . /app

RUN python -m compileall -q backend \
    && python -m unittest discover -s backend/tests -t backend/tests

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=4)"

CMD ["python", "scripts/cloud_entrypoint.py", "--config", "config.example.yaml"]
