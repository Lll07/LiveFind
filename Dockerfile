FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8765 \
    LIVEFIND_DB_PATH=/var/lib/livefind/livefind.sqlite3

WORKDIR /app
RUN mkdir -p /var/lib/livefind && chown 10001:10001 /var/lib/livefind
COPY livefind/ ./livefind/
COPY web/ ./web/
COPY data/products.json data/sku_inventory.json data/rag_anchor_evidence.json ./data/

USER 10001:10001
EXPOSE 8765
CMD ["python", "-m", "livefind.server"]
