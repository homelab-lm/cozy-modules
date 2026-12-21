# Keycloak

Keycloak supplies OIDC identities and group-to-role mapping for Cozystack. It removes the need to distribute long-lived dashboard tokens after the identity flow has been verified.

## Activation plan

1. Capture current token-based dashboard access and retain a private emergency administrator credential.
2. Reserve and validate the Keycloak hostname, certificate, issuer URL, and redirect URIs.
3. Enable the official Keycloak packages and OIDC platform settings.
4. Create disposable users for cluster administrator, tenant administrator, and tenant viewer roles.
5. Verify dashboard login, `kubectl` OIDC login, allowed tenant operations, denied sibling-tenant operations, logout, and emergency recovery.

The official package installation is two cluster-scoped Packages:
`cozystack.keycloak` and `cozystack.keycloak-operator`. They depend on the
existing networking and PostgreSQL operator packages. The `cozy` realm and
group mappings are configured by the official `keycloak-configure` release
after the Talos OIDC issuer and the platform OIDC values are present.

## Rollback

Keep token-based emergency access until browser and API flows are tested. Disable the OIDC feature before removing the identity service only after dependencies, users, and client applications are inventoried.

## Secrets

The bootstrap administrator password, client secrets, and user credentials remain in Kubernetes secrets or the configured secret store. They never belong in this repository or test output.

## Local user provisioning

Run `scripts/provision_miguel.py` only after the official Cozystack OIDC
configuration has created the `cozy` realm and the
`cozystack-cluster-admin` group. The script does not create realms and does
not print bootstrap credentials, user passwords, or access tokens.

Use a local port-forward to `keycloak-http` with the configured Keycloak host
header. The existing Cozystack administrator kubeconfig and dashboard token
remain the recovery path while browser login is verified.

Use a mode-600 local email file for Miguel's approved identity. The script
sets Miguel Lomeli's basic profile, verifies the email without sending mail,
and clears only the Keycloak `UPDATE_PROFILE` action. It preserves an existing
password unless `--reset-existing-password` is explicitly supplied.

```sh
kubectl -n cozy-keycloak port-forward svc/keycloak-http 18080:8080
python3 security/keycloak/scripts/provision_miguel.py \
  --host keycloak.<platform-host> \
  --kubeconfig /path/to/admin.kubeconfig \
  --password-file /private/path/miguel-password \
  --email-file /private/path/miguel-email
```
