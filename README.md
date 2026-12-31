# infra-vps

A K3s (Kubernetes) based infrastructure for a personal VPS.

- **Deployment:** Argo CD (GitOps), Kustomize, Helm
- **CI/CD:** GitHub Actions, Docker, Trivy, GitHub Container Registry (GHCR)
- **Monitoring:** Prometheus, Grafana, Node Exporter
- **Secrets:** Sealed Secrets
- **HTTPS and routing:** Caddy
- **Databases:** PostgreSQL

## Instructions

Read the [runbook](RUNBOOK.md).

## Architecture

### Infrastructure

<!-- markdownlint-disable-file MD041 -->

```mermaid
flowchart LR
    browser([Browser]) -->|HTTPS| edge
    git["infra-vps · master"] -->|manifests| argo

    subgraph cluster["Single VPS · K3s"]
        edge[Caddy] --> home[Homepage]
        edge -->|static files| ow[Obiad web]
        edge -->|/api/*| oa[Obiad API]
        edge --> cw[Changes web]
        edge <-->|HTTP and WS| game[Achtung]
        cw -->|/api/*| ca[Changes API]
        oa --> meals[(Obiad PostgreSQL)]
        ca --> records[(Changes PostgreSQL)]
        ca --> audio[(Audio)]

        argo[Argo CD] -. sync .-> state["Apps · edge · monitoring"]
        grafana[Grafana] -->|query| prom[Prometheus]
        prom -. scrape .-> targets["Homepage · APIs · Achtung · node exporter"]
    end

    admin([Operator]) -->|private forward| grafana
    style cluster fill:transparent,stroke:#94a3b8,stroke-width:1px
    classDef default fill:#f1f5f9,stroke:#94a3b8,color:#0f172a
    classDef gateway fill:#164e63,stroke:#0e7490,color:#fff
    classDef storage fill:#fef3c7,stroke:#b45309,color:#78350f
    classDef control fill:#ede9fe,stroke:#7c3aed,color:#4c1d95
    class edge gateway
    class meals,records,audio storage
    class argo,grafana,prom control
```

### Build and publish images

```mermaid
flowchart LR
    build[Build app images] --> scan[Trivy scan]
    scan -->|push| ghcr[(Private GHCR)]
    ghcr -->|pull by digest| verify[Verify release]
    verify --> bot[Release bot]
    bot --> pr[Digest PR]

    classDef default fill:#f1f5f9,stroke:#94a3b8,color:#0f172a
    classDef registry fill:#fef3c7,stroke:#b45309,color:#78350f
    classDef release fill:#164e63,stroke:#0e7490,color:#fff
    class ghcr registry
    class pr release
```

### Deploy a release

Each PR pins the image digests for one app. Argo CD syncs after the merge.

```mermaid
flowchart LR
    pr[Digest PR] -->|checks and merge| git["infra-vps · master"]
    git -->|manifests| argo[Argo CD]
    argo -->|sync| k3s[K3s]
    ghcr[(Private GHCR)] -->|images by digest| k3s
    k3s --> home[Homepage]
    k3s --> obiad[Obiad]
    k3s --> changes[Changes]
    k3s --> game[Achtung]

    classDef default fill:#f1f5f9,stroke:#94a3b8,color:#0f172a
    classDef registry fill:#fef3c7,stroke:#b45309,color:#78350f
    classDef release fill:#164e63,stroke:#0e7490,color:#fff
    classDef control fill:#ede9fe,stroke:#7c3aed,color:#4c1d95
    class ghcr registry
    class pr release
    class argo control
```

## License

MIT
