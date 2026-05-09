FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

# Browser binaries are optional at runtime. They are installed so enabling
# USE_PLAYWRIGHT_RENDERER=true does not require rebuilding the image.
RUN playwright install --with-deps chromium

COPY . .

CMD ["python", "-m", "avito_bot.main"]
