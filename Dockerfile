# Reviewed upstream indexes; runtime dependency lock currently targets Linux/amd64 only.
# Docker CLI 29.9.3; registry rechecked for rc.2.
FROM docker@sha256:2357639ad1ea7d0194134bf3292622fd4e562483966ed674e5d7c945b5f3b28d AS dockercli

FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS dependencies
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY requirements-build.lock requirements.lock ./
# http-ece is source-only. Its build backend is locked too, and stays in this stage.
RUN python -m pip install --no-cache-dir --require-hashes --no-deps -r requirements-build.lock \
    && python -m pip install --no-cache-dir --require-hashes --no-build-isolation --no-deps \
       --target /runtime -r requirements.lock \
    && PYTHONPATH=/runtime python -m pip check
# Upstream wheels include development tests with public example signing keys; omit unused fixtures.
RUN rm -rf /runtime/py_vapid/tests /runtime/pywebpush/tests
COPY build/fetch_compose.py /build/fetch_compose.py
RUN python /build/fetch_compose.py

FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS runtime
# Keep Python's shared libraries and apt/coreutils dependencies. Remove unused
# privileged utilities and Perl; retain dpkg inventory for honest final scanning.
RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && apt-get install --yes --only-upgrade --no-install-recommends zlib1g \
    && apt-get purge --yes --allow-remove-essential util-linux util-linux-extra mount login bsdutils \
       libblkid1 libmount1 libsmartcols1 perl-base ncurses-bin \
    && apt-get autoremove --yes \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall --yes pip setuptools wheel \
    && rm -rf /usr/local/lib/python3.12/ensurepip /root/.cache
# Flatten only the reviewed runtime filesystem: deleted tools are absent from
# final layers too. Package records/licences remain with the retained libraries.
FROM scratch
COPY --from=runtime / /
COPY --from=dependencies /runtime/ /usr/local/lib/python3.12/site-packages/
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=dependencies /build/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
COPY LICENSE /usr/share/licenses/mudhut/LICENSE
COPY licenses/ /usr/share/licenses/mudhut/tools/

WORKDIR /app
COPY mudhut ./mudhut
ARG UPDATE_REPO=""
ARG REVISION=""
ARG VERSION="0.54.1"
LABEL org.opencontainers.image.title="Mudhut" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.revision=$REVISION \
      org.opencontainers.image.version=$VERSION
ENV PATH=/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=C.UTF-8 \
    MUDHUT_UPDATE_REPO=$UPDATE_REPO \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MUDHUT_DATA_DIR=/data \
    MUDHUT_STACKS_DIR=/stacks \
    MUDHUT_PORT=8080 \
    MUDHUT_PLAYER_PORT=8081
EXPOSE 8080 8081
VOLUME ["/data", "/stacks"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -m mudhut.healthcheck
# Docker socket access grants host-level authority. Use a dedicated host/VM.
CMD ["python", "-m", "mudhut"]
