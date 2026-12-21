FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv/finsim
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .

# Données persistantes (base SQLite + sauvegardes) : montez un volume sur /data
RUN useradd --system --uid 10001 finsim && mkdir -p /data && chown -R finsim /data /srv/finsim
USER finsim
ENV DATABASE=/data/finsim.db BACKUP_DIR=/data/backups LOCALMODE=no GUNICORN_BIND=0.0.0.0:8000 FORWARDED_ALLOW_IPS=*
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status==200 else 1)"
CMD ["gunicorn", "-c", "gunicorn.conf.py", "wsgi:app"]
