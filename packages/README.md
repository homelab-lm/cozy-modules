# OCI packaging policy

This directory is reserved for concrete Cozystack PackageSource content.

Native Cozystack packages are not copied here. Their source and lifecycle stay
with the official Cozystack package repository. A future package in this
directory must install a real integration component and include its paired
ApplicationDefinition registration when it is a user-installable application.

The module catalog and its planning CLI are local administration tooling. They
do not create a placeholder PackageSource or Marketplace card.
