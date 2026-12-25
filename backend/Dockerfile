FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MPLBACKEND=Agg
RUN --mount=type=secret,id=build_ca --mount=type=bind,target=/src \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi; \
    pip install --no-cache-dir -r /src/requirements.txt && useradd -m researcher && \
    cp -r /src/app /src/migrations /srv/ && chmod -R a+rX /srv/app /srv/migrations
WORKDIR /srv
USER researcher
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
