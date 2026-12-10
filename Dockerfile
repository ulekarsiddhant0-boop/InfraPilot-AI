FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    INFRAPILOT_DB=/var/lib/infrapilot/infrapilot.sqlite3

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && mkdir -p /var/lib/infrapilot \
    && chown 10001:10001 /var/lib/infrapilot

COPY infrapilot ./infrapilot
COPY static ./static

USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "infrapilot", "--host", "0.0.0.0"]
