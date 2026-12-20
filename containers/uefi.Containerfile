FROM docker.io/library/ubuntu:22.04@sha256:b682e31336cc8e0a73ed91ab32b7a95e32591c5ff09994490a20accf9b3600f9
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential git gcc-aarch64-linux-gnu python3-virtualenv python3-pip \
    mono-devel ca-certificates ca-certificates-mono libmono-system-net-http4.0-cil \
    libmono-system-io-compression-filesystem4.0-cil libmono-system-runtime-serialization4.0-cil \
    libmono-system-web4.0-cil acpica-tools device-tree-compiler uuid-dev nasm \
    libssl-dev liblzma-dev curl unzip bc
WORKDIR /work
