FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 approveit \
    && mkdir -p /data && chown approveit:approveit /data
WORKDIR /app
COPY approveit/ ./approveit/
USER approveit
EXPOSE 8765
CMD ["python", "-m", "approveit.server", "--host", "0.0.0.0", "--data", "/data/history.sqlite3"]
