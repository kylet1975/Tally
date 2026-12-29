web: gunicorn config.asgi:application --worker-class uvicorn.workers.UvicornWorker --workers 2 --bind 0.0.0.0:$PORT
release: python manage.py collectstatic --noinput
