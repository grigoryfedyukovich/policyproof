FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --system policyproof && useradd --system --gid policyproof --create-home policyproof
WORKDIR /app

COPY pyproject.toml README.md ./
COPY backend ./backend
RUN python -m pip install --upgrade pip && \
    python -m pip install '.[enterprise,llm]'

USER policyproof
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
