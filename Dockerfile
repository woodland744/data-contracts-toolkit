# Toolchain images (KTD1). The base is pinned by digest, the same one streaming-reference-platform
# runs; docs/decisions/0001-toolchain-pins.md records every pin and when it was resolved.
#
# Targets:
#   dev     Python 3.12 with the hash-locked toolchain (requirements.lock): tests, builds, checks
#   oracle  the same base with only requirements-oracle.lock (jsonschema): the differential
#           oracle, which never sees this package (KTD8)

FROM python:3.12-slim-trixie@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1 AS base
ARG UID=1000
ARG GID=1000
ENV TZ=UTC \
    LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN groupadd -g "${GID}" app && useradd -u "${UID}" -g "${GID}" -m -d /home/app app

FROM base AS dev
# en_US and tr_TR are installed so the in-run locale checks activate a real locale (KTD13).
RUN apt-get update \
 && apt-get install -y --no-install-recommends locales=2.41-12+deb13u4 \
 && printf 'en_US.UTF-8 UTF-8\ntr_TR.UTF-8 UTF-8\n' > /etc/locale.gen \
 && locale-gen \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock && rm /tmp/requirements.lock
WORKDIR /workspace
USER ${UID}:${GID}

FROM base AS oracle
COPY requirements-oracle.lock /tmp/requirements-oracle.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-oracle.lock && rm /tmp/requirements-oracle.lock \
 && mkdir /oracle
# The image's own files by content (KTD36): oracle/check.py allows a file outside /oracle only if its
# path and SHA-256 (or symlink target) are in this manifest, so nothing mounted or added later passes.
# Size, mode and owner are kept too, for the few root-only files the runtime user cannot read.
RUN python - <<'EOF'
import hashlib, json, os
manifest = {}
for top, dirs, files in os.walk("/"):
    if top in ("/proc", "/sys", "/dev") or top.startswith(("/proc/", "/sys/", "/dev/")):
        dirs[:] = []
        continue
    links = [d for d in dirs if os.path.islink(os.path.join(top, d))]
    dirs[:] = [d for d in dirs if d not in links]
    for name in files + links:
        path = os.path.join(top, name)
        if os.path.islink(path):
            manifest[path] = ["link:" + os.readlink(path)]
        elif os.path.isfile(path):
            info = os.lstat(path)
            with open(path, "rb") as handle:
                manifest[path] = [hashlib.sha256(handle.read()).hexdigest(), info.st_size, info.st_mode, info.st_uid]
with open("/opt/oracle-image.json", "w", encoding="ascii") as out:
    json.dump(manifest, out, sort_keys=True)
EOF
WORKDIR /oracle
USER ${UID}:${GID}
