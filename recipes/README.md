# Declarative module recipes

`v1alpha1.json` is a versioned, reviewed input for an administrator or future
automation. It does not apply Kubernetes patches, create provider resources, or
handle credentials. `cozy_modules.recipes.render_recipe` renders operations only
after a profile has supplied the non-secret environment references it needs.

Native operations preserve Cozystack ownership:

- tenant services use a merge patch of the owning `Tenant` resource;
- official packages use the existing `cozystack.cozystack-platform` Package and
  add a package name only after reading its current list and resource version;
- Monitoring values are a patch of the controller-owned `Monitoring` resource;
- adopted and external components render evidence/runbook operations, not an
  invented installer.

`<required:...>` is intentionally a blocker. It records an environment input
that must be approved outside Git, such as a DNS name, an NFS export, a backup
bucket reference, a provisioning VLAN, or a provider credential reference.

The renderer does not turn historical runtime evidence into a claim that a
production configuration is complete. Apply any rendered native operation only
in a coordinated change window and run the listed verification afterward.
