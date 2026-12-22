FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install ".[parquet]"

# Example schemas, so the image can be tried without mounting anything.
COPY examples /opt/testdatacraft/examples

# Run as a normal user; /data is where schemas and output are mounted.
RUN useradd --create-home --uid 10001 tdc && mkdir /data && chown tdc /data
USER tdc
WORKDIR /data

ENTRYPOINT ["tdc"]
CMD ["--help"]
