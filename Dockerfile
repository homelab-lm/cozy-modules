ARG PYTHON_IMAGE=python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534
FROM ${PYTHON_IMAGE} AS kubectl

ARG KUBECTL_VERSION=v1.36.5
ARG KUBECTL_SHA256=33bc88a24c3b09cf55bfd59e6ca977881b61fc3f25ab65bc80c65b430248648e

RUN apt-get update \
    && apt-get install --no-install-recommends --yes ca-certificates curl \
    && curl --fail --location --proto '=https' --tlsv1.2 \
      "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
      --output /usr/local/bin/kubectl \
    && echo "${KUBECTL_SHA256}  /usr/local/bin/kubectl" | sha256sum --check \
    && chmod 0555 /usr/local/bin/kubectl \
    && rm -rf /var/lib/apt/lists/*

FROM ${PYTHON_IMAGE}

WORKDIR /app

COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --disable-pip-version-check --no-compile --require-hashes -r /tmp/requirements.lock \
    && rm /tmp/requirements.lock

COPY --from=kubectl /usr/local/bin/kubectl /usr/local/bin/kubectl
COPY cozy_modules /app/cozy_modules
COPY ui /app/ui
COPY verification.json /app/verification.json
COPY schemas /app/schemas
COPY profiles /app/profiles
COPY core /app/core
COPY storage /app/storage
COPY networking /app/networking
COPY security /app/security
COPY observability /app/observability
COPY serverless /app/serverless
COPY hardware /app/hardware
COPY gpu /app/gpu
COPY recipes /app/recipes

ENV COZY_MODULES_ROOT=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER 10001
EXPOSE 8080
ENTRYPOINT ["python", "-m", "ui.server"]
