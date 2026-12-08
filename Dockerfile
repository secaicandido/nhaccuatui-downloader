FROM python:3.15-slim

# ffmpeg é necessário apenas para streams HLS (.m3u8).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .

RUN mkdir -p /downloads && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /downloads /app
USER appuser

VOLUME ["/downloads"]
ENTRYPOINT ["nhaccuatui-downloader"]
CMD ["--help"]
