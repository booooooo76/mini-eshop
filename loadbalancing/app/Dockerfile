FROM python:3.12-slim

RUN pip install --no-cache-dir boto3==1.44.3 \
    && useradd --system --no-create-home app

WORKDIR /app
COPY serverless/src/handler.py loadbalancing/app/server.py loadbalancing/app/metrics.py loadbalancing/app/init_table.py ./

USER app
EXPOSE 8000
CMD ["python", "-u", "server.py"]
