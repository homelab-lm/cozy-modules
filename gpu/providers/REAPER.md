# External GPU lease reaper

Vast does not accept a provider-side expiry in the instance create request. A
production deployment must run an independent scheduled reaper that reads the
private lease journal, lists the provider resources, validates the recorded
provider, ID and `cozy-modules-` label, then destroys only overdue matching
resources. The reaper must continue after the launching process exits.

RunPod receives `stopAt` in addition to the same external reaper. Stopping does
not guarantee removal of storage charges, so the reaper terminates expired test
Pods after preserving any explicitly requested volume.

The launch process records a lease before waiting for readiness. A retry keeps
the same RunPod request ID and reconciles by provider resource ID and label
before issuing another create request. Run `python -m gpu.providers.reaper
--journal private-leases.jsonl` from an independent scheduler for a dry run.
Add `--execute` and the provider credential paths only after reviewing output.
