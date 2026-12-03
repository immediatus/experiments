# Cluster kit

The posts' Parts 3 to 5 rest on models of Kubernetes flow control and admission. This kit runs the real thing for Parts 3 to 5: the released
`kube-apiserver`, `kube-controller-manager` and `kube-scheduler` of Kubernetes 1.37.3 with `etcd`, as ordinary
processes, with no container runtime and no root. [kwok](https://kwok.sigs.k8s.io) plays the nodes, binding pods and
reporting them Running, and the webhooks are small local HTTPS servers. Admission, the order of mutating webhooks,
their reinvocation and the ReplicaSet controller's retries are Kubernetes's own code.

| File | What it does |
|---|---|
| [`controlplane.py`](controlplane.py) | Makes the certificates and starts or stops etcd, the API server, the controller manager, the scheduler and kwok; the helpers every demonstration shares: `kubectl`, `ca_bundle`, `server_version` and `record`, which writes a result to [`recorded/`](recorded/) |
| [`webhooks.py`](webhooks.py) | The webhooks: an injector, a reader of every container, an enabler that labels the pod, and one that only admits; `start` runs one as a child process |
| [`demo_order.py`](demo_order.py) | Part 5: the order of mutating webhooks and their reinvocation decide the admitted pod (T133) |
| [`demo_storm.py`](demo_storm.py) | Part 3: with a small concurrency limit and a short history, informers whose watches fall behind the compacted history are answered 410 in the middle of a watch and list again, and above a count the lists keep themselves going: Part 3's sustained re-listing, reached by a sibling of the trigger path its propositions derive (T134) |
| [`demo_cycle.py`](demo_cycle.py) | Part 4: two fail-closed injectors strand themselves and an application that each alone lets recover (T132) |
| [`recorded/order.json`](recorded/order.json), [`recorded/cycle.json`](recorded/cycle.json), [`recorded/storm.json`](recorded/storm.json), [`recorded/storm-control.json`](recorded/storm-control.json) | The stored results the sections read |

To rerun them, put the binaries in one folder (Kubernetes 1.37.3 server binaries and `kubectl` from dl.k8s.io,
etcd 3.5.17, kwok 0.8.0 and its `stage-fast.yaml`), install the Python package `cryptography`, and run:

```bash
export K8S_BIN=/path/to/binaries
python3 cluster/controlplane.py up /tmp/kit
kubectl --kubeconfig /tmp/kit/kubeconfig apply -f - <<'EOF'
apiVersion: v1
kind: Node
metadata: {name: kwok-node-0, annotations: {kwok.x-k8s.io/node: fake}, labels: {type: kwok}}
EOF
python3 cluster/demo_order.py /tmp/kit
python3 cluster/demo_cycle.py /tmp/kit
python3 cluster/controlplane.py down /tmp/kit

# Part 3: a server with a small concurrency limit, no watch cache for configmaps and a short history
python3 cluster/controlplane.py up /tmp/storm --max-requests-inflight=4 --max-mutating-requests-inflight=2 \
    --watch-cache-sizes=configmaps#0 --etcd-compaction-interval=15s
python3 cluster/demo_storm.py /tmp/storm 50 100 150 200 300
python3 cluster/controlplane.py down /tmp/storm
# the control: the same history and informers with the default concurrency limit
python3 cluster/controlplane.py up /tmp/control --watch-cache-sizes=configmaps#0 --etcd-compaction-interval=15s
python3 cluster/demo_storm.py /tmp/control 300 --out storm-control.json
python3 cluster/controlplane.py down /tmp/control
```

What it does not show: a real kubelet, real injectors, or network failures. The storm runs on one machine whose
processor the server, etcd and every client share, so it shows the mechanism and its two regimes, not the threshold's
value at production scale. In [`demo_cycle.py`](demo_cycle.py) a webhook's server runs
exactly while a pod of its deployment runs, and stops at the instant its pods are lost, which is what a webhook served
by its own pods does. A reboot of nodes that keep their pods would not reach admission at all, because the kubelet
restarts the pods it has without creating new ones; the cycle binds when pods must be created again.
