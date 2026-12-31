FROM python:3.12-slim AS deps
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
RUN pip install --timeout 120 --no-cache-dir torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu
COPY docker-requirements.txt requirements.txt ./
RUN pip install --retries 4 --timeout 120 --no-cache-dir -r docker-requirements.txt && useradd -m runner && mkdir -p /srv/data/db && chown -R runner:runner /srv/data
FROM deps AS runtime
COPY policies/ policies/
COPY benchmarks/sources.json benchmarks/sources.json
COPY backend/ backend/
COPY deployment/__init__.py deployment/mysql_local.py deployment/verify_container.py deployment/
COPY frontend/index.html frontend/style.css frontend/studio.html frontend/
COPY frontend/dist/workspace.js frontend/dist/
COPY versions/retrieval.json versions/chat-eval.json versions/
COPY versions/v2/dashboard.json versions/v2/dashboard.json
USER runner
ENV HF_HUB_OFFLINE=1 KB_DEVICE=cpu KB_GROUNDED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["python","-m","backend.api.app"]
