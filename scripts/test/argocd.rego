package trivy

# Argo must apply Services and NetworkPolicies in the five workload namespaces.
# Reassess the namespace Roles at the next quarterly review.
ignore {
    input.ID == "KSV-0056"
    startswith(input.Message, "Role 'vps-sync' ")
    time.now_ns() < time.parse_rfc3339_ns("2027-03-19T00:00:00Z")
}
