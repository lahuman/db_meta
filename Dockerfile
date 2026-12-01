FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock \
    && useradd --system --uid 10001 standards
COPY alembic.ini ./
COPY migrations/ migrations/
COPY dictionary/ dictionary/
COPY --from=frontend /build/dist/ web/dist/
RUN chmod -R a+rX alembic.ini migrations dictionary web/dist
USER standards
EXPOSE 8000
CMD ["sh", "-ec", "alembic upgrade head && python -m dictionary.bootstrap && exec uvicorn dictionary.main:app --host 0.0.0.0 --port 8000"]
