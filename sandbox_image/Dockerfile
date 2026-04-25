FROM python:3.12-slim

RUN pip install --no-cache-dir \
    numpy==1.26.4 \
    pandas==2.2.3 \
    plotly==5.24.1

WORKDIR /sandbox

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && useradd -m -u 1001 sandbox

USER sandbox

ENTRYPOINT ["/entrypoint.sh"]
