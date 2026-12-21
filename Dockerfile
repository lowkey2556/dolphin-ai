FROM python:3.11-slim

# PYTHONPATH=/app: import our packages from the source tree, which also holds
# their data files (db/schema.sql, rules/*.yaml, templates, quiz banks).
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app \
    HF_HOME=/models INDEX_PATH=/app/data/index/chunks.faiss
WORKDIR /app

# CPU-only PyTorch (no CUDA download), then the other libraries from
# pyproject.toml. Our code is copied after, so a code change doesn't reinstall them.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml ./
RUN python -c "import tomllib; p = tomllib.load(open('pyproject.toml', 'rb'))['project']; \
    print('\n'.join(p['dependencies'] + p['optional-dependencies']['dev'] + p['optional-dependencies']['ml']))" \
    > /tmp/requirements.txt && pip install --no-cache-dir -r /tmp/requirements.txt

COPY contracts contracts
COPY builder builder
COPY blocks blocks
COPY rules rules
COPY records records
COPY knowledge knowledge
COPY api api
COPY stubs stubs
COPY runtime runtime
COPY fakeruntime fakeruntime
COPY db db
COPY configs configs
COPY scripts scripts
COPY demo demo
COPY docs/samples docs/samples
COPY tests tests

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
