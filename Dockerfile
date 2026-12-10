FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml ./
COPY contracts contracts
COPY blocks blocks
COPY rules rules
COPY records records
COPY knowledge knowledge
COPY api api
COPY stubs stubs
RUN pip install --no-cache-dir ".[dev]"

COPY configs configs
COPY tests tests

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
