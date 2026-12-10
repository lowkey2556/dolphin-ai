FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HF_HOME=/models INDEX_PATH=/app/data/index/chunks.faiss
WORKDIR /app

# CPU-only PyTorch (no CUDA download), then the rest.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml ./
COPY contracts contracts
COPY blocks blocks
COPY rules rules
COPY records records
COPY knowledge knowledge
COPY api api
COPY stubs stubs
COPY fakeruntime fakeruntime
RUN pip install --no-cache-dir ".[dev,ml]"

COPY db db
COPY configs configs
COPY scripts scripts
COPY tests tests

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
