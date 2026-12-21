# Keycloak runtime evidence

Date: 2026-12-21

- Official Packages `cozystack.keycloak` and `cozystack.keycloak-operator` reconciled Ready.
- Keycloak, its PostgreSQL cluster, and the Keycloak operator reached Ready.
- The official `keycloak-configure` release reconciled Ready after Talos OIDC and platform OIDC configuration were applied.
- The CA-verified OIDC discovery document served the `cozy` realm issuer.
- User `miguel` was created once, assigned to `cozystack-cluster-admin`, and its required profile action was completed without a password reset.
- An Authorization Code flow with PKCE for the public `kubernetes` client completed successfully. The resulting identity had `preferred_username` set to `miguel` and the expected cluster-admin group claim.
- The Miguel OIDC token received HTTP 200 from the nodes, tenant namespaces, taps, and Package APIs.
- An independent browser test completed Keycloak login and reached the Cozystack Dashboard. The authenticated session received HTTP 200 from tenant namespaces and taps.
- Existing administrator kubeconfig and token-based emergency access were retained throughout the rollout.

Credentials, authorization codes, access tokens, email addresses, and callback parameters are intentionally absent from this evidence.
