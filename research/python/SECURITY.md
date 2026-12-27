# Security and scope

Research prototype; not suitable for untrusted commercial games as-is.
The signing keys identify protocol members, not honest players. Quorum proofs require
the stated honest-threshold and same-membership assumptions. Code-only user discovery,
correlated outages, malicious routing, Sybil admission, identity and roster consensus,
persistent vote logs, replay across restarts, anti-cheat, economic rewards, privacy,
rate limiting, congestion, MTU, and automatic re-configuration need independent study.

Default tests and demo use virtual or loopback-only traffic. Public STUN is opt-in in
the earlier connectivity prototype; no public DHT or game relay is required or contacted
by the v0.6 experiment. A responsible public release should establish a vulnerability
reporting channel and review protocol security before recommending production use.

## v0.7 exact field additions

The signed leaf bundle is full input evidence, not a threshold certificate or
a SNARK. The receiver verifies every signature and scope before atomic install.
A conflicting record observed at one peer triggers a local conflict; two
disjoint peer sets could receive different valid signatures, so local detection
does not establish global non-equivocation. Positions and power are bounded but
not proven to derive from a legal game state. Invite/answer secrets and IPs
must remain private; don't run untrusted invitations on a production network.
The loopback fault harness uses temporary real keys; seeded simulator keys are
publicly reconstructible and must never be used in actual play. Replay windows
and ACKs are transport-scoped; the application proof does not authenticate the
transport address. Research matches are finite, retain input and proof history
for audit, and do not implement safely bounded long-running state reclamation,
distributed membership or defenses against a malicious peer exhausting resources.
A speculative view is never a committed outcome. Avoid ranked, paid, private
or adversarial production usage until an independent security review.

The ZDF7 manual field manifest is authenticated using the shared invitation
secret and binds ordered signed join cards and game configuration to the
network context. A room member knows the secret and may construct competing
manifests; players must compare the room digest privately. The fixed IPv4
endpoint transport performs no authenticated address migration and no
automatic multi-candidate probing. Public STUN is optional and only used
for a single initial candidate, not for reliability or game traffic.
