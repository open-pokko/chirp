FROM python:3.15-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 1000 -m chirp && mkdir /models && chown 1000 /models
COPY server.py .
USER 1000
ENV CHIRP_DIR=/models CHIRP_LISTEN=0.0.0.0:8000 HF_HOME=/models/hf
VOLUME /models
EXPOSE 8000
CMD ["python", "server.py"]
