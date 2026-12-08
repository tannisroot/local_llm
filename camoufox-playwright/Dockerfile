# Configurable uv version
ARG UV_VERSION=0.13.7

# Use the official uv image based on Debian Trixie Slim
FROM ghcr.io/astral-sh/uv:${UV_VERSION}-trixie-slim

# Configurable package versions
ARG CAMOUFOX_VERSION=0.5.9
ARG CAMOUFOX_MCP_VERSION=0.1.6
ARG PYTHON_VERSION=3.14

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

# Create the camoufox user with UID/GID 1000 and prepare the install dir
RUN useradd --uid 1000 --user-group --create-home --shell /bin/bash camoufox

# Keep uv tools, Python installations, and cache under /home/camoufox so UID 1000 has full access
ENV HOME=/home/camoufox \
    UV_CACHE_DIR=/home/camoufox/.cache/uv \
    UV_TOOL_DIR=/home/camoufox/.local/share/uv/tools \
    UV_TOOL_BIN_DIR=/home/camoufox/.local/bin \
    UV_PYTHON_INSTALL_DIR=/home/camoufox/.local/share/uv/python \
    PATH="/home/camoufox/.local/bin:${PATH}"

USER camoufox
WORKDIR /home/camoufox

# Install camoufox-playwright-mcp with camoufox into a persistent uv tool environment and download the browser
RUN uv tool install --python "${PYTHON_VERSION}" --with "camoufox==${CAMOUFOX_VERSION}" "camoufox-playwright-mcp==${CAMOUFOX_MCP_VERSION}" \
    && camoufox-playwright-mcp install-browser