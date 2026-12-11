FROM python:3.11-slim
WORKDIR /app
# Debian security updates and current packaging tools (fixes base image findings).
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* && \
    pip install --no-cache-dir --upgrade pip setuptools wheel
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip uninstall -y pip
COPY . ./server
ENV PYTHONPATH=/app
CMD ["uvicorn", "server.legacy.main:app", "--host", "0.0.0.0", "--port", "8000"]

