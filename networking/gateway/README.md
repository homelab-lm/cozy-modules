# Gateway

Gateway API is an opt-in tenant service. A tenant with `gateway: true` receives a Gateway managed by Cozystack. Other tenants inherit the closest ancestor Gateway. It is useful when a tenant needs a separate load balancer IP, certificate boundary, or custom apex domain.

## Activation plan

1. Capture the current Platform Package, root Tenant, LoadBalancer services, ingress routes, DNS records, and certificates.
2. Confirm that a gateway class and an unused LoadBalancer address are available. Give the test tenant a nonzero `services.loadbalancers` quota.
3. Keep `gateway.enabled: false` for the first test. This preserves current platform dashboard and API ingress routes. Tenant Gateway creation is controlled independently by `tenant.spec.gateway`.
4. Enable `gateway: true` only on an isolated test tenant.
5. Create a disposable HTTPRoute and verify HTTPS, certificate issuance, route isolation, and a pre-existing ingress route.
6. Record the assigned address and rollback path before enabling a production tenant. Decide separately whether the platform should later publish its own services through Gateway API.

## Disable and rollback

Remove the test tenant route first. Review dependencies, certificates, external DNS, and consumer endpoints before disabling the tenant flag. Gateway changes never replace ingress routes automatically.

## Evidence

Record the generated `TenantGateway`, Gateway, Service address, certificate state, HTTP result, and the result of the inherited ingress regression check.
