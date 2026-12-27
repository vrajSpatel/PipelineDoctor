# Image for the Pipeline Doctor API and the demo generator (same code base).
# Build from the repository root:  docker build -f backend/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PD_CONFIG_PATH=/app/config/pipeline_doctor.yaml

WORKDIR /app

# Dependencies first so code changes do not reinstall everything.
COPY pyproject.toml README.md ./
COPY backend/pipeline_doctor/__init__.py backend/pipeline_doctor/__init__.py
RUN pip install --upgrade pip && pip install .

COPY backend ./backend
RUN pip install --no-deps --force-reinstall .
COPY demo ./demo
COPY config ./config

RUN useradd --create-home --uid 1000 doctor && mkdir -p /app/demo/results && chown -R doctor /app
USER doctor

EXPOSE 8000
CMD ["python", "-m", "pipeline_doctor", "serve", "--host", "0.0.0.0", "--port", "8000"]
