---
title: "Harvest Now, Decrypt Never: Moving a Homelab Kubernetes Cluster to Post-Quantum Cryptography"
date: "2026-12-06"
categories:
  - "security"
  - "kubernetes"
  - "networking"
  - "cryptography"
tags:
  - "post-quantum"
  - "ml-kem"
  - "tls"
  - "linkerd"
  - "sops"
  - "dns"
  - "matrix"
  - "kubernetes"
aliases:
  - /2026/post-quantum-homelab
cover:
  image: "cover.png"
  alt: "A glowing teal lattice between two server stacks, with amber and teal traces running across the circuit board."
  relative: true
---

--------------------------------------------------
# Introduction

No cryptographically relevant quantum computer exists today. People often cite that fact as a reason to defer a post-quantum migration, and I think they draw the wrong conclusion from it.

The threat that matters now is *harvest now, decrypt later*. An adversary who records encrypted traffic or copies encrypted files has no need to break them this year; it needs only to keep them until it can. Any secret whose value outlasts the arrival of a capable quantum computer is therefore already exposed, in the sense that the ciphertext protecting it can be collected today.

My cluster gives that threat an unusually concrete form. Its GitOps repository is public, and every Kubernetes Secret in it is committed as SOPS ciphertext that anyone can clone. If a future quantum computer can break the key protecting that ciphertext, every secret in the repository has, in effect, a delayed publication date.

Over a few days in early December I moved the cluster to post-quantum key exchange wherever the software permitted it, beginning with the secrets in that public repository and ending with a scheduled check intended to keep the result from eroding.

--------------------------------------------------------
# What "Post-Quantum" Means Here

Two properties of the mechanisms below are frequently misunderstood.

**Every mechanism is a hybrid.** Each one combines [ML-KEM-768](https://csrc.nist.gov/pubs/fips/203/final), the lattice-based key encapsulation mechanism NIST standardized from Kyber, with classical X25519. In TLS this is the `X25519MLKEM768` group defined in [RFC 10024](https://www.rfc-editor.org/rfc/rfc10024). An attacker must break both components to recover the session key. If ML-KEM proves to have a classical weakness, the connection is no weaker than X25519 alone; if a quantum computer breaks X25519, ML-KEM still holds.

**Only the key exchange changed.** Harvest-now-decrypt-later is a confidentiality problem, and post-quantum key exchange addresses it. The certificates and signatures in this cluster remain ECDSA, RSA, or Ed25519. A future quantum computer could forge those signatures. A forgery, however, is an active attack that must occur in real time; it cannot be applied retroactively to traffic recorded in 2026. Post-quantum signatures warrant adoption once the ecosystem supports them; they would do nothing, however, for traffic an adversary has already recorded.

--------------------------------------------------------
# Layer 1: Secrets at Rest in a Public Repository

The secrets came first because their justification was the clearest. SOPS encrypts each secret's data key to one or more [age](https://github.com/FiloSottile/age) recipients, and the cluster's recipient had been an ordinary X25519 age key. age 1.3 added a hybrid recipient type, generated with `age-keygen -pq`, whose public key begins with `age1pq1`. The move itself took three steps:

1. Generate the hybrid key and add it to the repository's `.sops.yaml` creation rules.
2. Run `sops rotate` on every encrypted file. Rotation generates fresh data keys, which matters here: history still holds the old data keys wrapped under the old recipient, and reusing them would have left the new ciphertext exactly as exposed as the old.
3. Replace the private key in the Argo CD decryption secret that ksops reads.

The third step depends on order. Argo CD self-heals from its cached manifests, and when I patched the live decryption secret before the re-encrypted files reached `main`, Argo reverted the patch. The sequence that works is to push the re-encrypted repository first and swap the key afterward.

Re-encrypting `main` does nothing about history. Every earlier commit still contained X25519-only ciphertext, which is precisely what a patient adversary would collect. I rewrote history with `git filter-repo`, replacing 845 old ciphertext blobs with placeholders, and force-pushed every branch. GitHub's `refs/pull/*` references still point at the old commits, and only GitHub Support can purge them; a public repository cannot be fully recalled.

The same hybrid age recipient now encrypts the application backups that leave the cluster for the NAS. Those archives and the secrets in Git share one scheme.

--------------------------------------------------------
# Layer 2: The Edge

All HTTP ingress terminates at [Envoy Gateway](https://gateway.envoyproxy.io/), and this layer required no work. Envoy 1.40, built on BoringSSL, already offers `X25519MLKEM768` and prefers it whenever the client does. I confirmed the behavior from a client running OpenSSL 3.5 or later:

```sh
openssl s_client -connect matrix.white.fm:443 -servername matrix.white.fm \
  -groups X25519MLKEM768 -brief
# Negotiated TLS1.3 group: X25519MLKEM768
```

Current releases of Chrome, Firefox, and Safari offer the hybrid group by default, and ordinary browser traffic to the cluster consequently negotiates it already. Older clients fall back to X25519 without error.

--------------------------------------------------------
# Layer 3: East-West Traffic with Linkerd

The larger exposure in a Kubernetes cluster lies behind the edge: Envoy to the application, the application to its database, and one service to another. Most of that traffic historically crossed the node network in plaintext, on the assumption that the network itself was trustworthy.

I installed [Linkerd](https://linkerd.io/) (edge-26.11.3) in CNI mode, with cert-manager managing its issuer certificate and native sidecars enabled, which lets Jobs complete normally. Linkerd's proxy negotiates TLS 1.3 with `X25519MLKEM768` for mTLS between meshed pods, a result I confirmed on a live proxy. The mesh now covers about 107 namespaces.

The cryptographic configuration took little effort. The operational lessons were these:

- **Every NetworkPolicy needs a sibling.** Meshed traffic arrives on the proxy's inbound port, 4143, instead of the application's own port. A policy that admits Postgres on 5432 silently blocks Postgres once both ends are meshed. For every policy I generate a `<name>-l5d` sibling that admits 4143 from the same peers, plus the control plane and kube-dns for egress-isolated pods, and I keep the siblings in Git.
- **TCP probes lose their meaning.** The proxy accepts every TCP connection on behalf of the application, and a `tcpSocket` probe therefore always passes. A cluster-wide MutatingAdmissionPolicy rewrites those probes into exec probes that connect to `127.0.0.1` inside the pod.
- **Some ports must bypass the proxy.** Services that need the real client address or already carry end-to-end TLS (mail, DNS, the DERP relay, syslog ingest, and Envoy's own listeners) use `skip-inbound-ports`. Server-speaks-first protocols such as `rtl_tcp` need `opaque-ports`.
- **Storage failures resemble mesh failures.** Several workloads that appeared to break under the mesh were in fact stalled on slow Longhorn volumes. When a pod never passes its startup probe, check what the application process is waiting for before blaming the proxy. Figuring this out early would have saved me a considerable amount of time and troubleshooting.

A few namespaces remain outside the mesh by design: `kube-system`; cert-manager, which issues the mesh identities and cannot depend on them; the storage and load-balancer control planes; and a handful of hostNetwork workloads, such as Homebridge, whose networking conflicts with the proxy's traffic redirection.

--------------------------------------------------------
# Layer 4: DNS

Discussions of encryption frequently omit DNS, yet a DNS query log is a remarkably complete record of a household's activity. The cluster runs four [Technitium](https://technitium.com/dns/) replicas that serve DNS-over-TLS, DNS-over-QUIC, and DNS-over-HTTPS, including HTTP/3.

Technitium is a .NET application, and .NET delegates TLS to the system's OpenSSL. The upstream image shipped an OpenSSL release without ML-KEM. Until upstream moves, I build a local image that copies the upstream binaries onto a .NET runtime base with OpenSSL 3.5. Without any code change, every encrypted DNS protocol began negotiating `X25519MLKEM768`.

The cost is maintenance. Renovate can bump the base image, but each upstream Technitium release requires a manual rebuild and a new digest until upstream ships a newer OpenSSL itself.

Managed Apple devices receive a configuration profile that directs them to the encrypted resolvers while they are at home. Plain DNS on port 53 remains available for devices that cannot use encrypted DNS, and that traffic is neither encrypted nor post-quantum.

--------------------------------------------------------
# Layer 5: Databases and Applications

Inside the mesh, Linkerd already protects each database connection. Some applications, however, open their own TLS sessions, and each of those requires individual attention.

**PostgreSQL.** One workload, a virtual UniFi AI Key, requires TLS between its own components. PostgreSQL 17 cannot negotiate ML-KEM, because its `ssl_ecdh_curve` setting accepts a single classical curve. PostgreSQL 18 introduced `ssl_groups`, which accepts a list of groups. I rebuilt that image on PostgreSQL 18 with `ssl_groups = 'X25519MLKEM768'` and TLS 1.3 only, and the server now refuses any client that offers only classical groups. The same workload carries one accepted exception: a video ingest path for which the upstream protocol offers only plaintext.

**Matrix.** My Matrix homeserver shows where a deployment's reach ends. Clients reach Synapse through Envoy, and Synapse reaches its database through the mesh; both paths are covered. Outbound federation was an open question, because Synapse opens those connections itself through Twisted and pyOpenSSL, and its behavior depends on the OpenSSL bundled with the `cryptography` package and on whether Twisted pins a curve list. I tested it with the exact Synapse image running in production. `cryptography` bundles OpenSSL 4.0, Twisted leaves the default groups intact on modern OpenSSL, and connections to matrix.org negotiate `X25519MLKEM768`.

End-to-end encryption lies beyond the deployment's reach. Matrix's Olm and Megolm protocols use Curve25519 and Ed25519. Proposals to move Olm's handshake to PQXDH exist ([matrix-spec#2491](https://github.com/matrix-org/matrix-spec/issues/2491) and [#2492](https://github.com/matrix-org/matrix-spec/issues/2492)), with a prototype in [vodozemac#120](https://github.com/matrix-org/vodozemac/pull/120), but none of that work is specified or shipped. Every network hop to and from my server is post-quantum; the message contents inside an encrypted room are not.

--------------------------------------------------------
# Keeping It That Way

Post-quantum support is easy to lose without noticing. A base image update, a library that begins pinning a curve list, or a change to a proxy's configuration can each return a connection to X25519 without any visible error, because the fallback is deliberately invisible.

For Matrix, I added a daily CronJob that runs in the same pinned Synapse image as the homeserver. It builds its TLS context from Twisted's `CertificateOptions`, which Synapse's federation client wraps, connects to my own endpoints, and reads the negotiated group:

```text
pyOpenSSL 26.4.0 | cryptography 50.0.1 | OpenSSL 4.0.2 25 Aug 2026
PASS required matrix.white.fm: TLSv1.3 X25519MLKEM768
PASS required white.fm: TLSv1.3 X25519MLKEM768
PASS required element.white.fm: TLSv1.3 X25519MLKEM768
PASS info     matrix-federation.matrix.org: TLSv1.3 X25519MLKEM768
PASS info     matrix.org: TLSv1.3 X25519MLKEM768
```

My own hosts are required: a classical result for any of them fails the job and fires the cluster's existing CronJob-failure alert. Remote servers are informational, because another operator's configuration is outside my control and a change there is no regression of mine. The same pattern applies to every layer in this post: a scheduled check should assert the negotiated group itself, and a successful connection alone proves nothing about it.

--------------------------------------------------------
# What Is Still Classical

On December 6, 2026, the following remain classical:

- **Authentication.** Certificates and signing keys throughout the cluster, for the reasons given earlier.
- **Matrix end-to-end encryption.** Olm and Megolm, pending the upstream work.
- **Plain DNS on port 53.** Retained for devices that cannot use encrypted DNS.
- **Unmeshed namespaces.** The Kubernetes control plane, cert-manager, storage, and a few hostNetwork workloads.
- **Protocol-level plaintext.** At least one upstream protocol offers no TLS on one of its paths.
- **Anything already harvested.** Traffic recorded and ciphertext copied before the migration remain protected only by X25519. The migration limits future exposure; it cannot reach backward.

--------------------------------------------------------
# Security Notes

**The ciphertext is only as strong as the key handling.** A post-quantum recipient does nothing for secrets whose decryption key an attacker already holds. Before rewriting history to remove old ciphertext, scan it for plaintext keys as well.

**Fallback hides regressions.** Hybrid negotiation falls back to classical key exchange by design, which is the correct behavior for compatibility, and a regression consequently produces no error. Verify the negotiated group itself.

**Rewriting public history is incomplete.** Forks, clones, caches, and the hosting provider's own references can retain old objects indefinitely. Treat anything once published in a public repository as potentially collected, and rotate accordingly.

**ML-KEM is young.** NIST standardized it in 2024. The hybrid construction ensures that an unexpected weakness in ML-KEM cannot reduce security below what X25519 already provides.

--------------------------------------------------------
# Wrapping Up

The cryptographic change at most layers came down to one line of configuration or one library upgrade. I spent far more time on the surrounding work. The history rewrite touched every branch, and GitHub still holds the old pull-request refs. Linkerd needed a NetworkPolicy sibling for every policy in more than a hundred namespaces. Two images had to be rebuilt because their upstreams had not yet moved, and the Matrix check exists because I do not trust a silent fallback to stay unused.

The overhead is modest: an ML-KEM-768 key share and ciphertext add roughly a kilobyte in each direction to a TLS handshake, and current versions of OpenSSL, BoringSSL, and Linkerd's proxy already support the hybrid group. Recorded traffic cannot be protected retroactively, and the key exchange therefore has to change before the traffic is sent.

## Related Posts

- [One Encrypted Room Per Signal: Matrix as a Notification Hub on Kubernetes](/posts/encrypted-matrix-notification-hub/): the Matrix server whose federation and end-to-end encryption this post discusses.
- [Hermes: Encrypted Conversation, Deliberate Authority](/posts/hermes-encrypted-agent-authority/): another workload that depends on Matrix encryption.
- [No Proxy, No Fetch Tool: Capability-Scoped Internet Access for In-Cluster Agents](/posts/capability-scoped-agent-egress/): the NetworkPolicy layer that the Linkerd siblings extend.
- ['Split-Brain DNS' for Internal HTTPS with Let's Encrypt](/posts/https-for-homelab-internal-resources/): the internal certificate arrangement on which the encrypted DNS endpoints rely.


Questions or corrections are welcome. Start a [Discussion on GitHub](https://github.com/RobertDWhite/WhiteMatterTech/discussions), [submit a GitHub PR](https://github.com/RobertDWhite/WhiteMatterTech/pulls), or email me at [robert@whitematter.tech](mailto:robert@whitematter.tech).

Robert
