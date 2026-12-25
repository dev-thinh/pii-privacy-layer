FROM docker.io/library/python:3.12.11-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /srv
RUN groupadd --gid 10001 privacy && useradd --uid 10001 --gid privacy --create-home privacy

FROM base AS model
COPY app/__init__.py app/assets.py app/
COPY scripts/prepare_model.py scripts/
USER 10001:10001
RUN python -m scripts.prepare_model

FROM base AS test
COPY dev.txt .
RUN pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: --no-compile -r dev.txt && pip check
COPY --from=model /home/privacy/.cache/pii-service /home/privacy/.cache/pii-service
COPY app app
COPY tests tests
COPY benchmarks benchmarks
COPY docs/openapi.json docs/openapi.json
USER 10001:10001
CMD ["python","-m","pytest","-p","no:cacheprovider","-q"]

FROM base AS runtime
COPY requirements.txt .
RUN pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: --no-compile -r requirements.txt && pip check
COPY --from=model /home/privacy/.cache/pii-service /home/privacy/.cache/pii-service
COPY app app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3).close()"]
CMD ["python","-m","app.main","--container"]
