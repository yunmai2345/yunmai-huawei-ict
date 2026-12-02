FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    YUNMAI_HOST=0.0.0.0 \
    YUNMAI_PORT=8080

WORKDIR /app

COPY . /app

RUN python -m compileall -q backend \
    && python -m unittest discover -s backend/tests -t backend/tests

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=4)"

CMD ["python", "backend/main.py", "--config", "config.example.yaml"]

