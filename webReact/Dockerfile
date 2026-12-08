FROM node:20-alpine AS frontend
WORKDIR /frontend
COPY webReact/frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY webReact/frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Europe/Minsk
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
COPY --from=frontend /frontend/dist /app/webReact/frontend/dist
RUN touch /app/.env && mkdir -p /logs
EXPOSE 8090
CMD ["python", "webReact/run_service.py"]
