FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential gcc-mingw-w64-x86-64 nasm pkg-config ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY ffmpeg-9.0.2.tar.xz x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.gz /sources/
COPY build.sh /build.sh
RUN bash /build.sh

FROM scratch AS result
COPY --from=build /result/ /
