FROM python:3.15.2-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

ENV ROUTERANKER_SPRINGBOARD_ROOT=/app
ENV ROUTERANKER_ARTIFACT_ROOT=/app/data/processed/models
ENV ROUTERANKER_MODEL_FILE=p2_rf_demand.joblib
ENV ROUTERANKER_SERVING_BUNDLE=serving_bundle.joblib
ENV ROUTERANKER_FEATURE_CONTRACT=feature_contract.json
ENV ROUTERANKER_CTA_PROCESSED_DIR=/app/data/processed/cta_v1
ENV ROUTERANKER_PREPROCESSING_MANIFEST=preprocessing_manifest.json
ENV ROUTERANKER_P2_FEATURES_FILE=daily_forecasting_features_p2.csv
ENV ROUTERANKER_HISTORY_ROOT=/app/data/raw/ridership
ENV ROUTERANKER_HISTORY_FILE=cta_ridership.csv
ENV ROUTERANKER_OPERATIONAL_HISTORY_ROOT=/app/backend/data/operational/ridership
ENV ROUTERANKER_OPERATIONAL_HISTORY_FILE=latest_cache.json

COPY backend/requirements.txt /app/backend/requirements.txt

RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend/ /app/backend/

COPY routeranker-deployment-data.zip /tmp/routeranker-deployment-data.zip

RUN python -c "import zipfile; zipfile.ZipFile('/tmp/routeranker-deployment-data.zip').extractall('/app')" && rm /tmp/routeranker-deployment-data.zip

WORKDIR /app/backend

EXPOSE 10000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]

