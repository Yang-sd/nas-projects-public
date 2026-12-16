FROM alpine:3.22

RUN apk add --no-cache socat \
    && addgroup -g 10003 gateway \
    && adduser -D -H -u 10003 -G gateway gateway

USER gateway
EXPOSE 8080
ENTRYPOINT ["socat", "TCP-LISTEN:8080,reuseaddr,fork", "TCP:worker:8080"]
