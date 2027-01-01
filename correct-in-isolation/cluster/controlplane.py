"""A real Kubernetes control plane run as ordinary processes, with no container runtime and no root:

    python3 cluster/controlplane.py up DIR      start etcd, kube-apiserver, kube-controller-manager, kube-scheduler and
                                                kwok in DIR
    python3 cluster/controlplane.py down DIR    stop them

Arguments after DIR on 'up' are passed to kube-apiserver; restart_apiserver(DIR) restarts it with the same ones.

The binaries are found in $K8S_BIN (etcd, kube-apiserver, kube-controller-manager, kube-scheduler, kubectl, kwok, and kwok's
stage-fast.yaml, the stages that make nodes Ready and pods Running). The API server
and the controller manager are the released Kubernetes binaries, so admission, the ReplicaSet controller and their
retries are the real code. There is no kubelet: kwok plays the nodes, binding pods and reporting them Running, so
pods that the API server admits start, and pods it rejects never exist. Webhook servers run as local processes that
stand in for the pods serving them (cluster/webhooks.py).

Certificates are made with the Python package cryptography, which only this kit needs.
"""
from __future__ import annotations

import base64
import datetime
import ipaddress
import json
import os
import signal
import subprocess
import sys
import time

try:  # only the kit needs cryptography, to make its certificates
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
except ImportError:
    x509 = None

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.environ.get('K8S_BIN', '')
PORT = 6443


def _cert(name, key, issuer_key, issuer_name, ca=False, sans=(), org=None):
    """An X.509 certificate for key, signed by issuer_key, valid for 30 days, with the key identifiers and usages
    strict TLS clients require; a CA when ca is true, otherwise usable for both server and client authentication."""
    subject = [x509.NameAttribute(NameOID.COMMON_NAME, name)]
    if org:
        subject.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, org))
    now = datetime.datetime.now(datetime.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(x509.Name(subject)).issuer_name(issuer_name)
         .public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(hours=1)).not_valid_after(now + datetime.timedelta(days=30))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
         .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
         .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False)
         .add_extension(x509.KeyUsage(digital_signature=not ca, key_encipherment=not ca, key_cert_sign=ca, crl_sign=ca,
                                      content_commitment=False, data_encipherment=False, key_agreement=False,
                                      encipher_only=False, decipher_only=False), critical=True))
    if not ca:
        b = b.add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH,
                                                   x509.oid.ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
    if sans:
        b = b.add_extension(x509.SubjectAlternativeName(
            [x509.IPAddress(ipaddress.ip_address(s)) if s[0].isdigit() else x509.DNSName(s) for s in sans]), critical=False)
    return b.sign(issuer_key, hashes.SHA256())


def certificates(d: str) -> None:
    """Write a CA and certificates for the API server, the administrator, the webhooks and the service-account keys."""
    if x509 is None:
        sys.exit('the cluster kit needs the Python package cryptography: pip install cryptography')

    def key():
        return rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def write(name, k, c):
        with open(os.path.join(d, name + '.key'), 'wb') as f:
            f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                    serialization.NoEncryption()))
        with open(os.path.join(d, name + '.crt'), 'wb') as f:
            f.write(c.public_bytes(serialization.Encoding.PEM))
    ca_key = key()
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'kit-ca')])
    write('ca', ca_key, _cert('kit-ca', ca_key, ca_key, ca_name, ca=True))
    for name, sans, org in (('apiserver', ('127.0.0.1', 'localhost', '10.0.0.1'), None),
                            ('admin', (), 'system:masters'),
                            ('webhook', ('127.0.0.1', 'localhost'), None)):
        k = key()
        write(name, k, _cert(name, k, ca_key, ca_name, sans=sans, org=org))
    sa = key()
    with open(os.path.join(d, 'sa.key'), 'wb') as f:
        f.write(sa.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                 serialization.NoEncryption()))
    with open(os.path.join(d, 'sa.pub'), 'wb') as f:
        f.write(sa.public_key().public_bytes(serialization.Encoding.PEM,
                                             serialization.PublicFormat.SubjectPublicKeyInfo))


def kubeconfig(d: str) -> str:
    """Write a kubeconfig for the administrator; its path."""
    path = os.path.join(d, 'kubeconfig')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('''apiVersion: v1
kind: Config
clusters:
- name: kit
  cluster: {server: "https://127.0.0.1:%d", certificate-authority: "%s"}
users:
- name: admin
  user: {client-certificate: "%s", client-key: "%s"}
contexts:
- name: kit
  context: {cluster: kit, user: admin}
current-context: kit
''' % (PORT, os.path.join(d, 'ca.crt'), os.path.join(d, 'admin.crt'), os.path.join(d, 'admin.key')))
    return path


def start(d: str, name: str, args: list[str]) -> None:
    """Start a binary from BIN in a session of its own, logging to DIR/NAME.log and recording its pid in DIR/NAME.pid."""
    with open(os.path.join(d, name + '.log'), 'w', encoding='utf-8') as log:  # the child keeps its own descriptor
        p = subprocess.Popen([os.path.join(BIN, args[0])] + args[1:], stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=True)
    with open(os.path.join(d, name + '.pid'), 'w', encoding='utf-8') as f:
        f.write(str(p.pid))


def kubectl(d: str, *args: str, stdin: str | None = None, check: bool = True) -> str:
    """Run kubectl against the control plane in d; its standard output. Raises on failure unless check is False."""
    r = subprocess.run([os.path.join(BIN, 'kubectl'), '--kubeconfig', os.path.join(d, 'kubeconfig')] + list(args),
                       input=stdin, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(r.stderr)
    return r.stdout


def ca_bundle(d: str) -> str:
    """The control plane's CA certificate, base64-encoded as a webhook configuration's caBundle wants it."""
    with open(os.path.join(d, 'ca.crt'), 'rb') as f:
        return base64.b64encode(f.read()).decode()


def server_version(d: str) -> str:
    """The API server's version, as it reports it."""
    return json.loads(kubectl(d, 'version', '-o', 'json'))['serverVersion']['gitVersion']


def record(name: str, data: dict) -> str:
    """Write a demonstration's result to cluster/recorded/NAME, the file its section reads; the path."""
    folder = os.path.join(HERE, 'recorded')
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write('\n')
    return path


def wait_ready(d: str, timeout: float = 90) -> None:
    """Wait until the API server reports ready, or exit."""
    end = time.time() + timeout
    while time.time() < end:
        if kubectl(d, 'get', '--raw', '/readyz', check=False).strip() == 'ok':
            return
        time.sleep(1)
    sys.exit('the API server did not become ready; see %s/apiserver.log' % d)


def up(d: str, extra: tuple = ()) -> None:
    """Start etcd, the API server with any extra arguments, the controller manager, the scheduler and kwok."""
    os.makedirs(d, exist_ok=True)
    certificates(d)
    kc = kubeconfig(d)
    start(d, 'etcd', ['etcd', '--data-dir', os.path.join(d, 'etcd'), '--listen-client-urls', 'http://127.0.0.1:2379',
                      '--advertise-client-urls', 'http://127.0.0.1:2379', '--listen-peer-urls', 'http://127.0.0.1:2380'])
    time.sleep(2)
    p = lambda n: os.path.join(d, n)  # noqa: E731
    args = ['kube-apiserver', '--etcd-servers', 'http://127.0.0.1:2379', '--secure-port', str(PORT),
                           '--bind-address', '127.0.0.1', '--advertise-address', '127.0.0.1',
                           '--tls-cert-file', p('apiserver.crt'), '--tls-private-key-file', p('apiserver.key'),
                           '--client-ca-file', p('ca.crt'), '--service-account-key-file', p('sa.pub'),
                           '--service-account-signing-key-file', p('sa.key'),
                           '--service-account-issuer', 'https://kubernetes.default.svc', '--authorization-mode', 'RBAC',
                           '--service-cluster-ip-range', '10.0.0.0/24', '--enable-admission-plugins',
                           'NamespaceLifecycle,ServiceAccount,MutatingAdmissionWebhook,ValidatingAdmissionWebhook',
                           '--endpoint-reconciler-type', 'none'] + list(extra)
    with open(os.path.join(d, 'apiserver.args'), 'w', encoding='utf-8') as f:
        json.dump(args, f)
    start(d, 'apiserver', args)
    wait_ready(d)
    start(d, 'controller-manager', ['kube-controller-manager', '--kubeconfig', kc, '--leader-elect=false',
                                    '--controllers', 'replicaset-controller,deployment-controller,node-lifecycle-controller,namespace-controller,serviceaccount-controller,serviceaccount-token-controller,garbage-collector-controller',
                                    '--service-account-private-key-file', p('sa.key'), '--root-ca-file', p('ca.crt'),
                                    '--use-service-account-credentials=false'])
    start(d, 'scheduler', ['kube-scheduler', '--kubeconfig', kc, '--leader-elect=false', '--authentication-kubeconfig', kc,
                           '--authorization-kubeconfig', kc])
    start(d, 'kwok', ['kwok', '--kubeconfig', kc, '--manage-all-nodes=true', '--cidr', '10.0.1.1/24',
                      '--node-ip', '10.0.0.10', '--config', os.path.join(BIN, 'stage-fast.yaml')])
    print('control plane up in %s; kubeconfig %s' % (d, kc))


def restart_apiserver(d: str) -> None:
    """Stop the API server and start it again with the same arguments: every watch drops at once."""
    with open(os.path.join(d, 'apiserver.pid'), encoding='utf-8') as f:
        pid = int(f.read())
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    time.sleep(2)
    with open(os.path.join(d, 'apiserver.args'), encoding='utf-8') as f:
        args = json.load(f)
    start(d, 'apiserver', args)
    wait_ready(d)


def down(d: str) -> None:
    """Stop every process up() started."""
    for name in ('kwok', 'scheduler', 'controller-manager', 'apiserver', 'etcd'):
        path = os.path.join(d, name + '.pid')
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                pid = int(f.read())
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            os.remove(path)
    print('control plane down')


if __name__ == '__main__':
    if len(sys.argv) < 3 or sys.argv[1] not in ('up', 'down'):
        sys.exit(__doc__)
    if sys.argv[1] == 'up':
        up(os.path.abspath(sys.argv[2]), tuple(sys.argv[3:]))
    else:
        down(os.path.abspath(sys.argv[2]))
