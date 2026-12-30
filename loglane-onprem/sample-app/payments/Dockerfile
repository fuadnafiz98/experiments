FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN --mount=type=secret,id=trust if [ -f /run/secrets/trust ]; then export PIP_CERT=/run/secrets/trust; fi; pip install --no-cache-dir -q -r requirements.txt
COPY app.py ./
USER nobody
CMD ["opentelemetry-instrument", "flask", "--app", "app", "run", "--host", "0.0.0.0", "--port", "8000"]
