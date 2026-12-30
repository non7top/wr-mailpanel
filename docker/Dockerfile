FROM python:3.15-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HOME=/home/app
WORKDIR /app
# systemd is here for journalctl, used by the collector's journal mode
RUN rm -rf /var/lib/apt/lists/* && apt-get update && apt-get install -y --no-install-recommends systemd \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY relayd ./relayd
RUN pip install . && mkdir -p /data /home/app && chmod 1777 /data /home/app
USER 10001:10001
CMD ["python", "-m", "relayd.controld"]

FROM runtime AS dev
USER root
RUN pip install ".[dev]"
COPY tests ./tests
USER 10001:10001
