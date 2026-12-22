# OCI packaging policy

This directory is reserved for concrete Cozystack PackageSource content.

Native Cozystack packages are not copied here. Their source and lifecycle stay
with the official Cozystack package repository. A future package in this
directory must install a real integration component and include its paired
ApplicationDefinition registration when it is a user-installable application.

The `manager` component is an administrator-only integration. Its
`PackageSource` is intentionally privileged so Cozystack requires explicit
installation confirmation for its narrow cluster-wide RBAC. It is not a
Marketplace card and does not register an ApplicationDefinition.
