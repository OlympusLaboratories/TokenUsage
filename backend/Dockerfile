FROM python:3.14-slim-trixie AS programs
ADD --checksum=sha256:8e28298e689f84b8fbe66f09ecf9acade601a50383a2bf4631bb33dd1c21c401 \
    https://downloads.claude.ai/claude-code-releases/2.1.358/linux-arm64/claude /programs/claude
ADD --checksum=sha256:4ed8e88d543f90fb5d695303f739f3ec50a515cf1d8cf04f6c24e3d5c9b7409c \
    https://github.com/openai/codex/releases/download/rust-v0.180.0/codex-aarch64-unknown-linux-musl.tar.gz /tmp/codex.tar.gz
RUN tar -xzOf /tmp/codex.tar.gz codex-aarch64-unknown-linux-musl > /programs/codex \
    && chmod 755 /programs/claude /programs/codex

FROM python:3.14-slim-trixie
COPY --from=programs /programs/ /usr/local/bin/
COPY pyproject.toml /tmp/
RUN pip install --no-cache-dir --group /tmp/pyproject.toml:service
RUN useradd --uid 1000 --create-home tokenusage \
    && install -d -m 700 -o tokenusage -g tokenusage /logins/claude /logins/codex /logins/state \
    && mkdir /etc/codex \
    && echo 'cli_auth_credentials_store = "file"' > /etc/codex/config.toml
ENV CLAUDE_CONFIG_DIR=/logins/claude \
    CODEX_HOME=/logins/codex \
    STATE_DIR=/logins/state \
    PORT=8080 \
    DISABLE_AUTOUPDATER=1
USER tokenusage
WORKDIR /home/tokenusage
COPY tokenusage tokenusage
CMD ["sh", "-c", "mkdir -p -m 700 \"$CLAUDE_CONFIG_DIR\" \"$CODEX_HOME\" \"$STATE_DIR\" && exec python -m tokenusage.service"]
