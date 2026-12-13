FROM python:3.11-slim

WORKDIR /workspace

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PENTAIA_CONSOLE_HOST=0.0.0.0 \
    PENTAIA_CONSOLE_PORT=8080

COPY pyproject.toml README.md agents_skeleton.py pantheon_bootstrap.py pentaia_bootstrap.py ./
COPY heimdall ./heimdall
COPY mercurio ./mercurio
COPY iris ./iris
COPY tas ./tas
COPY zios ./zios
COPY pantheon_agents ./pantheon_agents
COPY frontend ./frontend

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir . \
    && useradd --create-home --shell /usr/sbin/nologin pantheon \
    && mkdir -p /data \
    && chown -R pantheon:pantheon /workspace /data

USER pantheon
EXPOSE 8080

CMD ["python", "-m", "uvicorn", "frontend.server:app", "--host", "0.0.0.0", "--port", "8080"]
