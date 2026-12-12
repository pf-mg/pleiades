# Worker agent in a container (optional; the supported installs are worker/install/).
# Docker Hardened Images pinned by digest, the same as deploy/Dockerfile.gateway.
# The runtime stage has no shell or package manager and runs as a non-root user.
ARG PYTHON_DEV_IMAGE=dhi.io/python:3.13-dev@sha256:5f8ad6e620a6ced3f0b72b85070959edd7f348ad258b8e76d540f3bbd6e7ea11
ARG PYTHON_RUNTIME_IMAGE=dhi.io/python:3.13@sha256:8a1a37cd6d25bfd928b042063a6bbaccff9e9019177fe0f1545321adcc5733d6

FROM ${PYTHON_DEV_IMAGE} AS builder
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --target /app/deps -r requirements.txt

FROM ${PYTHON_RUNTIME_IMAGE}
WORKDIR /app
COPY --from=builder /app/deps /app/deps
COPY cli ./cli
COPY runtimes ./runtimes
ENV PYTHONPATH=/app:/app/deps \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 65532:65532
CMD ["python", "-m", "cli", "run"]
