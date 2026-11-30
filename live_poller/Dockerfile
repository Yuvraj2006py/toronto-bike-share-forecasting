# Multi-stage: install deps in builder, slim runtime for always-on VPS / Pi.
FROM python:3.12-slim-bookworm AS builder

WORKDIR /build
COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

FROM python:3.12-slim-bookworm AS runtime

RUN useradd --create-home --uid 10001 poller
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    GBFS_DATA_DIR=/data/live

WORKDIR /app
COPY gbfs_poller ./gbfs_poller

RUN mkdir -p /data/live && chown -R poller:poller /data/live /app
USER poller

VOLUME ["/data/live"]

# Discover feeds from GBFS v3 auto-discovery; poll station_status ~every 60s.
ENTRYPOINT ["python", "-m", "gbfs_poller.poller"]
CMD ["--data-dir", "/data/live", "--interval-sec", "60", "--save-info-now"]
