# BootBox PXE rehearsal

## Physical candidate

The selected physical candidate is `r1-m90q4`, a Lenovo ThinkCentre M90q with
serial `MJ0EHAB3` and management MAC `8c:8c:aa:33:43:5c`. Its live Proxmox
identity was verified through SSH. It had zero virtual machines and zero
containers at selection time.

The physical trial remains pending. It must use a live PXE boot only and must
not install Talos, overwrite either local NVMe disk, or change the existing
Proxmox boot configuration permanently.

## Virtual Smee result

An isolated rehearsal ran on `r1-m90q4` using a private bridge with no physical
ports, address, uplink, VLAN trunk, or route to the lab networks. The official
Smee v0.15.1 binary ran on the temporary host-network endpoint of that bridge.
An ephemeral UEFI QEMU client booted iPXE from a temporary EFI CD.

The observed flow was:

1. The UEFI client sent DHCP Discover on the private bridge.
2. Smee returned a reservation-mode Offer and ACK for `10.254.90.10`.
3. Smee served `ipxe.efi` over TFTP to the requesting client MAC.
4. The iPXE client fetched Smee's generated `/auto.ipxe` over HTTP with status
   `200`.

This is a runtime proof for Smee DHCP, TFTP, and HTTP on an isolated Layer 2
network. It does not prove a physical NIC PXE boot, the Cozystack BootBox
Package deployment, a Tinkerbell workflow, or a Talos installation.

## Isolation requirements

Smee must use a dedicated provisioning interface. Reservation-mode DHCP needs
`dhcp-addr=0.0.0.0:67` together with `dhcp-iface=<provisioning-interface>` so
it receives client broadcasts. The TFTP listener must set
`tftp-addr=<provisioning-address>` explicitly. Leaving that value unset may
bind TFTP to a management address.

The physical topology requires one of these designs:

- A dedicated provisioning VLAN with no other DHCP service, management host,
  rescue service, or production workload.
- A point-to-point Ethernet link between the selected Smee host interface and
  the Lenovo under test.

Do not expose the service on VLAN 99, VLAN 98, the shared bench connection, or
an unverified bridge.

## Cleanup verification

The rehearsal removed its Smee process, QEMU client, temporary containers,
private bridge, disk images, downloaded ISO, downloaded template, and host
address. No test VM, CT, bridge, DHCP listener, or test disk remained on
`r1-m90q4` after verification.

## Physical acceptance

The physical test is accepted only when all of these are evidenced:

- Current AMT or NanoKVM identity matches the selected serial and NIC MAC.
- Smee is bound only to the assigned provisioning interface.
- The Lenovo receives its reserved lease and retrieves its iPXE profile.
- Talos reaches the live boot stage without writing internal disks.
- The normal Proxmox boot path remains available after the temporary boot
  selection is cleared.
