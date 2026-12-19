{{/* Grant writes only where the root deploys workloads. */}}
{{ range $ns := list "homepage" "obiad" "changes" "edge" "observability" }}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: vps-sync
  namespace: {{ $ns }}
rules:
  - apiGroups: [""]
    resources: [services, configmaps, serviceaccounts, persistentvolumeclaims]
    verbs: &write [create, update, patch, delete]
  - apiGroups: [apps]
    resources: [deployments, daemonsets, statefulsets]
    verbs: *write
  - apiGroups: [batch]
    resources: [jobs]
    verbs: *write
  - apiGroups: [networking.k8s.io]
    resources: [networkpolicies]
    verbs: *write
  - apiGroups: [bitnami.com]
    resources: [sealedsecrets]
    verbs: *write
  - apiGroups: [rbac.authorization.k8s.io]
    resources: [roles, rolebindings]
    verbs: *write
  - apiGroups: [""]
    resources: [events]
    verbs: [create, list, patch]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: vps-sync
  namespace: {{ $ns }}
subjects:
  - kind: ServiceAccount
    name: argocd-application-controller
    namespace: argocd
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: vps-sync
{{ end }}
