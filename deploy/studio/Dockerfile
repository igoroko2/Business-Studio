FROM node:22-bookworm-slim AS frontend-build
WORKDIR /src
COPY package.json ./package.json
COPY package-lock.json ./package-lock.json
COPY tsconfig.base.json ./tsconfig.base.json
COPY frontend ./frontend
COPY blueprint ./blueprint
RUN npm ci --ignore-scripts && npm run build

FROM python:3.12-slim AS studio
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    BUSINESS_STUDIO_BUILDER_UI_DIR=/app/frontend/apps/builder/dist \
    BUSINESS_STUDIO_RUNTIME_UI_DIR=/app/frontend/apps/runtime-ui/dist \
    BUSINESS_STUDIO_PREVIEW_ROOT=/var/lib/business-studio/previews
WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY blueprint ./blueprint
COPY --from=frontend-build /src/frontend/apps/builder/dist ./frontend/apps/builder/dist
COPY --from=frontend-build /src/frontend/apps/runtime-ui/dist ./frontend/apps/runtime-ui/dist
RUN useradd --system --uid 10001 --create-home business-studio \
    && mkdir -p /var/lib/business-studio/previews \
    && chown -R 10001:10001 /app /var/lib/business-studio
USER 10001:10001
CMD ["uvicorn", "studio.app:app", "--host", "127.0.0.1", "--port", "8770"]
