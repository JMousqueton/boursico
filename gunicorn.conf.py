"""Configuration gunicorn de Boursico.

IMPORTANT : un SEUL processus (workers = 1). Le planificateur (cours horaires, classement, sauvegarde) tourne
dans le processus web ; plusieurs workers le démarreraient plusieurs fois. Le verrou en base évite les
doublons, mais un seul worker reste la configuration recommandée. La concurrence vient des threads.
"""
import os

bind = os.environ.get("GUNICORN_BIND", "127.0.0.1:8000")
workers = 1
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "8"))
timeout = 60
graceful_timeout = 30
keepalive = 5
max_requests = 5000              # recyclage du worker (le planificateur redémarre avec lui)
max_requests_jitter = 500
preload_app = False              # le planificateur doit démarrer dans le worker, pas dans le maître
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOGLEVEL", "info")
forwarded_allow_ips = os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1")
limit_request_line = 4094
limit_request_field_size = 8190
