FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* && mkdir /data && chown 65532:65532 /data
WORKDIR /opt/cuehouse
COPY *.py ./
COPY core/__init__.py core/
COPY static/ static/
ENV PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data MEDIA_ROOT=/media PORT=19248 HOST=127.0.0.1
USER 65532:65532
EXPOSE 19248
CMD ["python", "server.py"]
