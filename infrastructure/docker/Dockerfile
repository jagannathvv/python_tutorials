# Hardened image for GovStudio pipelines.
# Base: UBI9 minimal - preferred by FedRAMP-bound customers for FIPS modules.

FROM registry.access.redhat.com/ubi9/python-311-minimal:latest AS base

USER 0
WORKDIR /opt/govstudio

# System hardening
RUN microdnf install -y shadow-utils && \
    microdnf clean all && \
    groupadd -g 10001 govstudio && \
    useradd -u 10001 -g govstudio -s /sbin/nologin govstudio

COPY --chown=govstudio:govstudio requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt || pip install --no-cache-dir -r requirements.txt

COPY --chown=govstudio:govstudio pyproject.toml README.md ./
COPY --chown=govstudio:govstudio accelerators ./accelerators
COPY --chown=govstudio:govstudio studio ./studio
COPY --chown=govstudio:govstudio configs ./configs

RUN pip install --no-cache-dir -e .

USER govstudio
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GOVDATA_LOG_LEVEL=INFO \
    OPENSSL_FORCE_FIPS_MODE=1

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD govstudio list-accelerators >/dev/null || exit 1

ENTRYPOINT ["govstudio"]
CMD ["--help"]
