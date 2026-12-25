FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/.cache/huggingface \
    HF_HUB_DISABLE_TELEMETRY=1

WORKDIR /app

COPY requirements.txt .
# Install the CPU wheel first so sentence-transformers does not pull CUDA Torch.
RUN pip install --default-timeout=300 --retries 10 --no-cache-dir torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu \
    && pip install --default-timeout=300 --retries 10 --no-cache-dir -r requirements.txt

# Run as an unprivileged user. It owns only the model cache, not the code.
RUN useradd --uid 10001 --create-home app \
    && mkdir -p /app/.cache \
    && chown app:app /app/.cache
USER app

RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"
# Only used when RERANKER_ENABLED=true. About 90 MB, Apache-2.0.
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('cross-encoder/ms-marco-MiniLM-L6-v2', revision='233902d25c440f23af6f7d6e94d2946bac0bee0a', allow_patterns=['*.json', '*.txt', 'model.safetensors'])"

# The model is in the image, so startup does not need Hugging Face.
ENV HF_HUB_OFFLINE=1

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
