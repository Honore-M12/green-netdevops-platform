FROM alpine:3.22
RUN apk add --no-cache stress-ng
WORKDIR /tmp
USER 65532:65532
ENTRYPOINT ["stress-ng"]
