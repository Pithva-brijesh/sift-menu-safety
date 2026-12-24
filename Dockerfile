FROM node:24-alpine AS web-build
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ ./app/
COPY data/ ./data/
COPY --from=web-build /src/web/dist ./web/dist
RUN mkdir -p /app/state
ENV APP_DB_PATH=/app/state/menu_guard.sqlite3
ENV LLM_CACHE_PATH=/app/state/llm_cache.sqlite3
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
