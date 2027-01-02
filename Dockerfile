# Reproducible verification container for ChronIO.
#
#   docker build --target verify -t chronio-verify .
#   docker run --rm -v "$PWD:/work" -w /work chronio-verify make verify JOBS=4
#
# Use `--target full` to also install OCaml/Hardcaml for `make hw` and `make formal`.

FROM ubuntu:24.04 AS verify

ARG OSS_CAD_DATE=2026-12-25
ARG OSS_CAD_STAMP=20261225

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        curl \
        git \
        iverilog \
        make \
        python3 \
        python3-pip \
        python3-venv \
        sigrok-cli \
        tar \
        xz-utils \
    && rm -rf /var/lib/apt/lists/*

# Pinned OSS CAD Suite (Verilator, Yosys, SymbiYosys, bitwuzla, z3, mcy).
RUN curl -fsSL \
        "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/${OSS_CAD_DATE}/oss-cad-suite-linux-x64-${OSS_CAD_STAMP}.tgz" \
        -o /tmp/oss-cad-suite.tgz \
    && mkdir -p /opt \
    && tar -xzf /tmp/oss-cad-suite.tgz -C /opt \
    && rm -f /tmp/oss-cad-suite.tgz

# Pinned Python verification environment.
COPY requirements-verify.txt /tmp/requirements-verify.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements-verify.txt \
    && rm -f /tmp/requirements-verify.txt

# Keep Ubuntu /usr/bin/iverilog + /usr/bin/vvp aligned with Ubuntu libpython,
# while pulling pinned verilator / yosys / sby / mcy from /opt/oss-cad-suite/bin.
ENV PATH="/opt/venv/bin:/usr/local/bin:/usr/bin:/bin:/opt/oss-cad-suite/bin"

WORKDIR /work
CMD ["make", "verify"]


FROM verify AS full

RUN apt-get update && apt-get install -y --no-install-recommends \
        m4 \
        opam \
        pkg-config \
        libgmp-dev \
        zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

ENV OPAMROOT=/opt/opam
RUN opam init --disable-sandboxing --bare -y \
    && opam switch create chronio-5.1.1 5.1.1 -y \
    && opam install -y --switch=chronio-5.1.1 \
        dune.3.25.0 \
        base.v0.17.3 \
        core.v0.17.2 \
        hardcaml.v0.17.0 \
        hardcaml_waveterm.v0.17.0 \
        ppx_hardcaml.v0.17.0 \
        ppx_jane.v0.17.0 \
        ppx_expect.v0.17.0 \
    && opam clean -ac -y

ENV PATH="/opt/opam/chronio-5.1.1/bin:${PATH}"
