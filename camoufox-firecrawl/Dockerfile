
FROM python:3.12-slim

# Install dependencies for Camoufox (Firefox-based)
RUN apt-get update && apt-get install -y \
    # Firefox dependencies
    libgtk-3-0 \
    libdbus-glib-1-2 \
    libxt6 \
    libasound2 \
    libx11-xcb1 \
    libxcomposite1 \
    libxcursor1 \
    libxdamage1 \
    libxfixes3 \
    libxi6 \
    libxrandr2 \
    libxrender1 \
    libxss1 \
    libxtst6 \
    # Mesa OpenGL/EGL for WebGL support (software rendering via llvmpipe)
    # Without these, Firefox cannot create WebGL contexts -- a major bot detection signal
    # libegl1 -- named libegl1-mesa on bookworm, dropped in trixie
    libegl1 \
    libgl1-mesa-dri \
    libgbm1 \
    # Xvfb virtual display -- runs Camoufox as if on a real desktop (better anti-detection)
    xvfb \
    # Fonts
    fonts-liberation \
    fonts-noto-color-emoji \
    fontconfig \
    # Utils
    ca-certificates \
    curl \
    unzip \
    # yt-dlp runtime dependency
    python3-minimal \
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
