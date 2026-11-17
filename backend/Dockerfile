# UNVERIFIED: never built (Docker not installed on the development machine).
FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend backend
RUN pip install --no-cache-dir -e backend
ENV ZT_DATA_DIR=/app/data
