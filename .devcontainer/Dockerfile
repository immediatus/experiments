# The environment every check in this repository runs in: the Python CI lints with, the pinned lint
# tool, Java and TLC for the TLA+ specifications, and the .NET SDK and P for the P models. Running an
# experiment needs only Python; the rest is for the checks that would otherwise be skipped. Every download is
# pinned: the base image by digest, the archives by checksum, ruff by the hashes in requirements-dev.txt.
FROM mcr.microsoft.com/devcontainers/python:1-3.13-bookworm@sha256:0aa711e570b306c02946cdda67587ce8c65978dbb65691341cbcfd4854dfcfff

# Java for TLC; ICU for the .NET runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jre-headless libicu72 \
    && rm -rf /var/lib/apt/lists/*

# TLC: tla2tools.jar of the release the specifications were checked with, pinned by checksum.
RUN mkdir -p /opt/tla \
    && curl -fsSL "https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar" -o /opt/tla/tla2tools.jar \
    && echo "e1f11b75c4b5bc4478ba0ac5cb6ae28e40a01b0016bc33e0aa97da22dfdbcd7f  /opt/tla/tla2tools.jar" | sha256sum -c -
ENV TLA2TOOLS=/opt/tla/tla2tools.jar

# .NET 8, the runtime P 3.1.0 targets: one SDK release, checked against the SHA-512 Microsoft publishes for it in
# https://dotnetcli.blob.core.windows.net/dotnet/release-metadata/8.0/releases.json.
ENV DOTNET_ROOT=/usr/share/dotnet \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1
ARG DOTNET_SDK=8.0.428
RUN case "$(dpkg --print-architecture)" in \
      amd64) rid=x64; sha=33212bb99a2bf003973d41106c7e8fe94208a12958ff601d4a476be379403c85a7dc9183a6ec64dfb44ded7102965be09f35add1758e68e9251bae7891d7b7bf ;; \
      arm64) rid=arm64; sha=bcc10091e404baaec01d538be8bd7125a33a8338594a6a795b1036128ace747a450d3f1482f16210b6a7ee937b911488676109156ec2c905ce31030badb1b0f2 ;; \
      *) echo "no .NET SDK pinned for $(dpkg --print-architecture)" >&2; exit 1 ;; \
    esac \
    && curl -fsSL "https://builds.dotnet.microsoft.com/dotnet/Sdk/${DOTNET_SDK}/dotnet-sdk-${DOTNET_SDK}-linux-${rid}.tar.gz" -o /tmp/dotnet.tar.gz \
    && echo "${sha}  /tmp/dotnet.tar.gz" | sha512sum -c - \
    && mkdir -p "$DOTNET_ROOT" \
    && tar -xzf /tmp/dotnet.tar.gz -C "$DOTNET_ROOT" \
    && ln -s "$DOTNET_ROOT/dotnet" /usr/local/bin/dotnet \
    && rm /tmp/dotnet.tar.gz

# P, the version the models were checked with, installed where every user finds it.
RUN dotnet tool install P --version 3.1.0 --tool-path /opt/p \
    && ln -s /opt/p/p /usr/local/bin/p

# The lint tool CI runs, in the image itself, so every user of the container has the same ruff.
COPY requirements-dev.txt /tmp/requirements-dev.txt
RUN python3 -m pip install --no-cache-dir --require-hashes -r /tmp/requirements-dev.txt \
    && rm /tmp/requirements-dev.txt
