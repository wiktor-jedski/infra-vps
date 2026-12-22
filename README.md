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
        cw -->|/api/*| ca[Changes API]
        oa --> meals[(Obiad PostgreSQL)]
        ca --> records[(Changes PostgreSQL)]
        ca --> audio[(Audio)]

        argo[Argo CD] -. sync .-> state["Apps · edge · monitoring"]
        grafana[Grafana] -->|query| prom[Prometheus]
        prom -. scrape .-> targets["Homepage · APIs · node exporter"]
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
