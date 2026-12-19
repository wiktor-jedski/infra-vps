FROM python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS base

FROM base AS tools
WORKDIR /build
COPY --from=ghcr.io/astral-sh/uv:0.11.19@sha256:b46b03ddfcfbf8f547af7e9eaefdf8a39c8cebcba7c98858d3162bd28cf536f6 /uv /usr/local/bin/
COPY pyproject.toml uv.lock ./
RUN UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --locked --no-build --no-cache

ADD --checksum=sha256:551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb \
    https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz gitleaks.tgz
ADD --checksum=sha256:c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6 \
    https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz trivy.tgz
ADD --checksum=sha256:cb9e31198d3f63b44848bd0afc4c8efc56e6cfef9c93a4a39a211940e6decd61 \
    https://github.com/kubernetes-sigs/kustomize/releases/download/kustomize/v5.8.3/kustomize_v5.8.3_linux_amd64.tar.gz kustomize.tgz
ADD --checksum=sha256:6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656 \
    https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz helm.tgz
ADD --checksum=sha256:9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883 \
    https://github.com/yannh/kubeconform/releases/download/v0.8.0/kubeconform-linux-amd64.tar.gz kubeconform.tgz
ADD --checksum=sha256:8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 \
    https://github.com/rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz actionlint.tgz
RUN set -e; for tool in gitleaks trivy kustomize kubeconform actionlint; do \
        tar -xzf "$tool.tgz" -C /opt/venv/bin "$tool"; \
    done; \
    tar -xzf helm.tgz -C /opt/venv/bin --strip-components=1 linux-amd64/helm

FROM base
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=tools /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" HOME=/tmp
USER 65532:65532
CMD ["python", "-m", "scripts.test.validate_infrastructure"]
