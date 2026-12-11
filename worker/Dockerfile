FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY cli ./cli
COPY runtimes ./runtimes
ENV PYTHONPATH=/app
CMD ["python", "-m", "cli.headless"]

