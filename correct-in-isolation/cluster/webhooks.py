"""Admission webhooks for the cluster kit, served over HTTPS by the standard library.

Each webhook answers an AdmissionReview for a Pod with a JSON patch. The behaviours are the ones the posts reason
about, each idempotent:

- inject:  add a sidecar container named "sidecar" unless one is there (an injector, Part 5);
- stamp:   add the environment variable STAMPED=1 to every container that lacks it (a reader of every container);
- label:   add the label "enabled=true" to the pod (an enabler that changes who is called);
- allow:   admit the pod unchanged (a fail-closed webhook whose only effect is to need its server, Part 4).

`patch(kind, pod)` is the pure function the tests check; `serve(kind, port, cert, key)` runs a server in this
process, and `start(kind, port, d)` runs one as a child process with the control plane's webhook certificate.
"""
from __future__ import annotations

import base64
import http.server
import json
import os
import ssl
import subprocess
import sys


def patch(kind: str, pod: dict) -> list[dict]:
    """The JSON patch a webhook of the given kind returns for pod: empty when the pod already has its change."""
    spec = pod.get('spec', {})
    containers = spec.get('containers', [])
    if kind == 'inject':
        if any(c.get('name') == 'sidecar' for c in containers):
            return []
        return [{'op': 'add', 'path': '/spec/containers/-', 'value': {'name': 'sidecar', 'image': 'sidecar:1'}}]
    if kind == 'stamp':
        ops = []
        for i, c in enumerate(containers):
            env = c.get('env') or []
            if any(e.get('name') == 'STAMPED' for e in env):
                continue
            if env:
                ops.append({'op': 'add', 'path': '/spec/containers/%d/env/-' % i, 'value': {'name': 'STAMPED', 'value': '1'}})
            else:
                ops.append({'op': 'add', 'path': '/spec/containers/%d/env' % i, 'value': [{'name': 'STAMPED', 'value': '1'}]})
        return ops
    if kind == 'label':
        labels = pod.get('metadata', {}).get('labels')
        if labels is None:
            return [{'op': 'add', 'path': '/metadata/labels', 'value': {'enabled': 'true'}}]
        if labels.get('enabled') == 'true':
            return []
        return [{'op': 'add', 'path': '/metadata/labels/enabled', 'value': 'true'}]
    if kind == 'allow':
        return []
    raise ValueError(kind)


def review(kind: str, body: dict) -> dict:
    """The AdmissionReview response to a request body: allowed, with the patch when there is one."""
    req = body['request']
    ops = patch(kind, req['object'])
    resp = {'uid': req['uid'], 'allowed': True}
    if ops:
        resp['patchType'] = 'JSONPatch'
        resp['patch'] = base64.b64encode(json.dumps(ops).encode()).decode()
    return {'apiVersion': 'admission.k8s.io/v1', 'kind': 'AdmissionReview', 'response': resp}


def serve(kind: str, port: int, cert: str, key: str, log: str | None = None) -> None:
    """Serve a webhook over HTTPS on port until killed, appending one line per call to log when one is given."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 (the standard library's name)
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            out = json.dumps(review(kind, body)).encode()
            if log:
                with open(log, 'a', encoding='utf-8') as f:
                    f.write(json.dumps({'webhook': kind, 'pod': body['request']['object'].get('metadata', {}).get('generateName') or
                                        body['request']['object'].get('metadata', {}).get('name')}) + '\n')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()


def start(kind: str, port: int, d: str, log: str | None = None) -> subprocess.Popen:
    """Run a webhook of the given kind on port as a child process, with the certificate the control plane in d made."""
    args = [sys.executable, os.path.abspath(__file__), kind, str(port), os.path.join(d, 'webhook.crt'), os.path.join(d, 'webhook.key')]
    return subprocess.Popen(args + ([log] if log else []))


if __name__ == '__main__':
    serve(sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5] if len(sys.argv) > 5 else None)
