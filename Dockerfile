FROM node:24-alpine AS build
WORKDIR /ui
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY flashreserve ./flashreserve
COPY orderflow ./orderflow
COPY predictops ./predictops
COPY platform_api ./platform_api
COPY ops ./ops
COPY --from=build /ui/dist ./web/dist
USER 10001
EXPOSE 8000
CMD ["sh","-c","exec python -m uvicorn platform_api.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_WORKERS:-1}"]
