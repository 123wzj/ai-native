FROM python:3.12-slim-bookworm
ARG PYPI_INDEX=https://pypi.org/simple
ARG DEBIAN_MIRROR=https://deb.debian.org/debian
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 ARCADE_BROWSER_EXECUTABLE=/usr/bin/chromium-headless-shell
WORKDIR /app

RUN sed -i "s|http://deb.debian.org/debian|${DEBIAN_MIRROR}|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends chromium-headless-shell fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /checkpoints
COPY backend/pyproject.toml /tmp/arcade-pyproject.toml
RUN python -c "import tomllib; f=open('/tmp/arcade-pyproject.toml','rb'); print(*tomllib.load(f)['project']['dependencies'],sep='\n')" > /tmp/arcade-requirements.txt \
    && pip install --no-cache-dir --index-url "$PYPI_INDEX" -r /tmp/arcade-requirements.txt setuptools wheel

COPY backend /app
RUN pip install --no-cache-dir --no-deps --no-build-isolation .
CMD ["uvicorn", "ai_native.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--limit-concurrency", "64"]
