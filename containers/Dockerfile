ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG SNAPSHOT
ARG BUILDER_UID=1000
ARG BUILDER_GID=1000
COPY isrgrootx1.pem isrgrootx2.pem /tmp/bootstrap/
# Public CA bootstrap: retain HTTPS AND Ubuntu archive signature verification.
RUN cat /tmp/bootstrap/*.pem > /tmp/bootstrap-ca.pem && \
    printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d && chmod 755 /usr/sbin/policy-rc.d && \
    printf 'deb https://snapshot.ubuntu.com/ubuntu/%s/ focal main universe restricted multiverse\ndeb https://snapshot.ubuntu.com/ubuntu/%s/ focal-updates main universe restricted multiverse\ndeb https://snapshot.ubuntu.com/ubuntu/%s/ focal-security main universe restricted multiverse\n' "$SNAPSHOT" "$SNAPSHOT" "$SNAPSHOT" > /etc/apt/sources.list && \
    printf 'Acquire::https::CaInfo "/tmp/bootstrap-ca.pem";\nAcquire::Check-Valid-Until "false";\n' > /etc/apt/apt.conf.d/99snapshot && \
    apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      build-essential dpkg-dev rsync cpio kmod bzip2 gzip xz-utils zstd \
      git patch python3 python-is-python3 python3-yaml python3-pip ca-certificates curl \
      device-tree-compiler sudo abootimg binfmt-support binutils cpp dosfstools lbzip2 \
      libxml2-utils nfs-kernel-server qemu-user-static sshpass udev uuid-runtime whois \
      openssl lz4 zlib1g xmlstarlet xxd && \
    printf 'Acquire::Check-Valid-Until "false";\n' > /etc/apt/apt.conf.d/99snapshot && \
    mkdir -p /opt/jetson-builder && dpkg-query -W > /opt/jetson-builder/packages.lock && \
    printf '%s\n' "$SNAPSHOT" > /opt/jetson-builder/snapshot && \
    (getent group "$BUILDER_GID" || groupadd -g "$BUILDER_GID" builder) && useradd -m -u "$BUILDER_UID" -g "$BUILDER_GID" builder && \
    printf 'builder ALL=(ALL) NOPASSWD: ALL\n' > /etc/sudoers.d/builder
ENV JETSON_LOCKED_BUILDER=1
COPY run.py /opt/jetson-builder/run.py
USER builder
WORKDIR /workspace
ENTRYPOINT ["python3", "/opt/jetson-builder/run.py"]
