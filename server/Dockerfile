FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY dashboard ./dashboard
COPY fonts ./fonts
ENV TZ=Europe/Berlin PYTHONUNBUFFERED=1
EXPOSE 8080
USER nobody
CMD ["python", "-m", "dashboard.server", "/config/config.toml"]
