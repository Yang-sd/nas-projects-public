FROM alpine:3.22

ARG CC_SWITCH_VERSION=5.10.1
ARG CC_SWITCH_SHA256=be6836eb42cf6747b3830b15d87902fc6a1331c35263aa7590ed0a37a4430790

LABEL org.opencontainers.image.version="${CC_SWITCH_VERSION}"

COPY vendor/cc-switch-cli-linux-x64-musl.tar.gz /tmp/cc-switch.tar.gz

RUN apk add --no-cache ca-certificates tini \
    && addgroup -g 10002 ccswitch \
    && adduser -D -H -u 10002 -G ccswitch ccswitch \
    && echo "${CC_SWITCH_SHA256}  /tmp/cc-switch.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/cc-switch.tar.gz -C /usr/local/bin cc-switch \
    && chmod 0755 /usr/local/bin/cc-switch \
    && rm /tmp/cc-switch.tar.gz

COPY docker/cc-switch/entrypoint.sh /usr/local/bin/cc-switch-entrypoint
RUN chmod 0755 /usr/local/bin/cc-switch-entrypoint

ENV HOME=/home/ccswitch \
    CC_SWITCH_CONFIG_DIR=/var/lib/cc-switch \
    CODEX_HOME=/var/lib/codex

RUN mkdir -p "$HOME" "$CC_SWITCH_CONFIG_DIR" "$CODEX_HOME" \
    && chown -R ccswitch:ccswitch "$HOME" "$CC_SWITCH_CONFIG_DIR" "$CODEX_HOME"

USER ccswitch
EXPOSE 15722
ENTRYPOINT ["/sbin/tini", "--", "/usr/local/bin/cc-switch-entrypoint"]
