# ローカル LLM のタブを閉じ込めるコンテナ。作り直し: python local_mode/sandbox.py build
FROM node:24-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends git python3 python3-pip python3-venv ripgrep curl jq unzip ca-certificates iptables socat procps less build-essential \
 && rm -rf /var/lib/apt/lists/*
ARG CLAUDE_VERSION
RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_VERSION}" && claude --version
# ローカル LLM が操作するブラウザ。Chromium 自身の保護は、コンテナの制限を緩めないと使えないので切れている。守りはコンテナ
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright PLAYWRIGHT_MCP_BROWSER=chromium PLAYWRIGHT_MCP_OUTPUT_DIR=/tmp/browser
RUN npm install -g @playwright/cli@0.1.27 && apt-get update \
 && playwright-cli install-browser chromium --with-deps && apt-get install -y --no-install-recommends fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/* && chmod -R a+rX /opt/ms-playwright
# Windows 側で取り出したファイルを、全部変更ありと見なさないため
RUN git config --system core.autocrlf true && git config --system core.fileMode false && git config --system --add safe.directory '*'
RUN useradd --system --no-create-home relay && mkdir -p /claude /work && chown node:node /claude /work
COPY entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod 755 /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
