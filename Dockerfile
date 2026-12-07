# WIS2 Monitoring Events — application image (web, ingestion and listener).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

RUN useradd --create-home --uid 1000 wis2 \
    && mkdir -p /app/staticfiles /app/var /app/local \
    && chown -R wis2:wis2 /app/staticfiles /app/var /app/local \
    && chmod +x /app/docker/entrypoint.sh

USER wis2
EXPOSE 8000
ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["web"]
