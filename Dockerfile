FROM python:3.12-slim
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 bash procps default-jre-headless && rm -rf /var/lib/apt/lists/*
RUN pip install --timeout 120 --no-cache-dir torch==2.9.1+cpu --index-url https://download.pytorch.org/whl/cpu
COPY docker-requirements.txt requirements.txt
RUN pip install --retries 4 --timeout 120 --no-cache-dir -r requirements.txt && useradd -m runner && mkdir -p /srv/data/db && chown -R runner:runner /srv/data
COPY *.py studio.html skills.json ./
COPY web/index.html web/style.css web/
COPY web/dist web/dist
COPY versions/benchmark.json versions/retrieval.json versions/chat-eval.json versions/
USER runner
ENV HF_HUB_OFFLINE=1 KB_DEVICE=cpu
CMD ["python","app.py"]
