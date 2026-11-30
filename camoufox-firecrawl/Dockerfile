
FROM python:3.12-slim

# Firefox runtime libraries + Xvfb for virtual headless mode
RUN apt-get update && apt-get install -y --no-install-recommends \
    xvfb \
    libgtk-3-0 \
    libx11-xcb1 \
    libxt6 \
    libasound2 \
    libdbus-glib-1-2 \
    libxtst6 \
    libxrandr2 \
    libpci3 \
    libegl1 \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN groupadd --gid 1000 camoufox \
    && useradd \
        --uid 1000 \
        --gid 1000 \
        --create-home \
        --no-log-init \
        --shell /usr/sbin/nologin \
        camoufox

ENV HOME=/home/camoufox

WORKDIR /app

# Install Python packages
RUN pip install --no-cache-dir \
    "camoufox[geoip]" \
    fastapi \
    "uvicorn[standard]"

COPY server.py .

# Download browser and fingerprint model as root.
# HOME ensures browser and GeoIP are installed in camoufox's home.
RUN python -m camoufox fetch \
    && chown -R 1000:1000 /home/camoufox/.cache \
    && chmod -R a+rX /usr/local/lib/python3.12/site-packages/fpgen/data

# Run application as non-root
USER 1000:1000

EXPOSE 3000

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "3000"]
