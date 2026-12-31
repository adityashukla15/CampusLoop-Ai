FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    ML_ARTIFACTS_DIR=/data/ml-artifacts

WORKDIR /app

ARG INSTALL_FIREBASE_ADMIN=false

RUN groupadd --system --gid 10001 campusloop \
    && useradd --system --uid 10001 --gid campusloop \
        --home-dir /nonexistent --shell /usr/sbin/nologin campusloop \
    && mkdir -p /data/ml-artifacts \
    && chown -R campusloop:campusloop /data/ml-artifacts

COPY requirements.txt requirements-firebase.txt ./
RUN if [ "$INSTALL_FIREBASE_ADMIN" = "true" ]; then \
        python -m pip install --no-cache-dir --disable-pip-version-check \
            -r requirements-firebase.txt; \
    else \
        python -m pip install --no-cache-dir --disable-pip-version-check \
            -r requirements.txt; \
    fi

COPY --chown=campusloop:campusloop app ./app

USER campusloop:campusloop

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2)"

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
