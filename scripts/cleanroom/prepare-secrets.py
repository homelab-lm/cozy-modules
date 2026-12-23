"""Create cleanroom secrets from private inputs outside the repository."""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess
import time


def run(args: list[str], *, body: dict | None = None, timeout: int = 30, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args,
        input=json.dumps(body) if body is not None else None,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if check and result.returncode:
        raise RuntimeError(f"{args[0]} failed (exit {result.returncode}); stderr omitted to avoid credential leakage")
    return result


def wait_for(check, seconds: int, description: str) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            pass
        time.sleep(8)
    raise RuntimeError(f"Timed out waiting for {description}")


def certificate_has_key_ids(path: Path) -> bool:
    text = run(["openssl", "x509", "-in", str(path), "-noout", "-text"]).stdout
    return "X509v3 Authority Key Identifier" in text and "X509v3 Subject Key Identifier" in text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secrets-dir", type=Path, default=os.environ.get("COZY_CLEANROOM_SECRETS_DIR"),
                        required=not bool(os.environ.get("COZY_CLEANROOM_SECRETS_DIR")))
    parser.add_argument("--kubeconfig", type=Path, help="Defaults to <secrets-dir>/talos/kubeconfig")
    args = parser.parse_args()
    private = Path(args.secrets_dir).expanduser().resolve()
    pki = private / "pki"
    kubeconfig = (args.kubeconfig or private / "talos/kubeconfig").expanduser().resolve()
    kubectl = ["kubectl", "--kubeconfig", str(kubeconfig), "--request-timeout=15s"]

    ca = pki / "ca-v2.crt"
    leaf = pki / "wildcard-v2.crt"
    key = pki / "wildcard.key"
    pat_file = pki / "ghcr-read.private"
    if not all(path.is_file() for path in (ca, leaf, key, pat_file)):
        raise RuntimeError("Private input folder is missing one or more required v2 certificate/key files")
    if not certificate_has_key_ids(ca) or not certificate_has_key_ids(leaf):
        raise RuntimeError("Both v2 certificates must contain AKI and SKI extensions")
    run(["openssl", "verify", "-CAfile", str(ca), str(leaf)])
    cert_key = run(["sh", "-c", "openssl x509 -in \"$1\" -pubkey -noout | openssl pkey -pubin -outform DER | shasum -a 256", "sh", str(leaf)]).stdout.split()[0]
    private_key = run(["sh", "-c", "openssl pkey -in \"$1\" -pubout -outform DER | shasum -a 256", "sh", str(key)]).stdout.split()[0]
    if cert_key != private_key:
        raise RuntimeError("The v2 wildcard certificate does not match the private key")

    # A server-side dry-run exercises admission, including lineage.cozystack.io,
    # before this script creates any Secret objects.
    probe = [*kubectl, "create", "secret", "generic", "cleanroom-lineage-probe", "--from-literal=probe=ready",
             "-n", "cozy-modules-system", "--dry-run=server", "-o", "name"]
    wait_for(lambda: run(probe, check=False).returncode == 0, 600, "the Secret admission webhook")

    def create(namespace: str, name: str, values: dict[str, bytes | str], secret_type: str = "Opaque") -> None:
        encoded = {key: base64.b64encode(value.encode() if isinstance(value, str) else value).decode()
                   for key, value in values.items()}
        manifest = {"apiVersion": "v1", "kind": "Secret", "metadata": {"namespace": namespace, "name": name},
                    "type": secret_type, "data": encoded}
        run([*kubectl, "apply", "-f", "-"], body=manifest)
        print(f"Prepared Secret {namespace}/{name}", flush=True)

    token = pat_file.read_text().strip()
    docker_auth = base64.b64encode(f"lomeliDev:{token}".encode()).decode()
    docker_config = json.dumps({"auths": {"ghcr.io": {"auth": docker_auth}}})
    for namespace in ("cozy-system", "cozy-modules-system"):
        create(namespace, "cozy-modules-ghcr", {".dockerconfigjson": docker_config}, "kubernetes.io/dockerconfigjson")
    create("cozy-modules-system", "cozy-modules-oidc-client", {"client-secret-key": secrets.token_urlsafe(32)})
    create("cozy-modules-system", "cozy-modules-oauth2-proxy",
           {"cookie-secret": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()})
    create("cozy-modules-system", "cozy-modules-emergency", {"password": secrets.token_urlsafe(32)})
    login_password = secrets.token_urlsafe(32)
    create("cozy-modules-system", "cozy-modules-test-user", {"password": login_password})
    private_pki = pki / "login-password.private"
    private_pki.write_text(login_password + "\n")
    private_pki.chmod(0o600)
    create("cozy-modules-system", "cleanroom-ca", {"ca.crt": ca.read_bytes()})
    create("cozy-modules-system", "cozy-modules-tls",
           {"tls.crt": leaf.read_bytes(), "tls.key": key.read_bytes(), "ca.crt": ca.read_bytes()},
           "kubernetes.io/tls")
    wait_for(lambda: bool(run([*kubectl, "get", "ns", "cozy-velero", "--ignore-not-found", "-o", "name"], check=False).stdout.strip()),
             300, "cozy-velero namespace")
    create("cozy-velero", "cleanroom-backup-credentials",
           {"cloud": "[default]\naws_access_key_id=" + secrets.token_hex(12) +
            "\naws_secret_access_key=" + secrets.token_urlsafe(32) + "\n"})
    wait_for(lambda: bool(run([*kubectl, "get", "crd", "ipaddresspools.metallb.io", "--ignore-not-found", "-o", "name"], check=False).stdout.strip()),
             600, "MetalLB CRDs")
    wait_for(lambda: run([*kubectl, "apply", "-f", str(Path(__file__).with_name("metallb.yaml"))], check=False).returncode == 0,
             300, "MetalLB setup")
    print("Secret inputs validated and cleanroom Secrets prepared", flush=True)


if __name__ == "__main__":
    main()
