# Stage 1: build the React frontend
FROM node:20-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Python runtime with the API and the built frontend
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VIRTUALENVS_CREATE=false \
    WEBAPP_DATA_DIR=/data \
    FRONTEND_DIST=/app/frontend/dist
WORKDIR /app
RUN pip install --no-cache-dir poetry
COPY pyproject.toml ./
COPY poetry.lock* ./
RUN if [ ! -f poetry.lock ]; then poetry lock; fi \
    && poetry install --no-root --only main --no-interaction
COPY backend/ ./backend/
COPY --from=frontend /frontend/dist ./frontend/dist
VOLUME ["/data"]
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
