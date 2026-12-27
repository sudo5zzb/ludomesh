# LudoMesh

**Build multiplayer games without dedicated gameplay servers.**

[简体中文](README.zh-CN.md) · [SDK guide](docs/SDK.md) · [Results](docs/RESULTS.md) · [Production gates](docs/RELEASE_GATES.md)

LudoMesh is an open-source peer-to-peer game networking SDK and research project.
Its Constellation Architecture explores direct connectivity, participant-assisted
recovery, deterministic synchronization and larger distributed game worlds.

**Current status: v0.8.0-beta.1.** The runnable browser/Node SDK supports 2–16 player
fixed-roster rooms. It is not a production-certified, universal-NAT, or MMO SDK.
We keep research results separate from actual consumer-network validation.

## Quick start

Requires Node.js 20+ for the dependency-free browser SDK and signaling server. **Node.js 22+ is required for the optional native WebRTC adapter and the Node terminal game** (Werift 0.29.4).

```sh
git clone https://github.com/sudo5zzb/ludomesh.git
cd ludomesh
npm ci
npm start
```

Open http://127.0.0.1:8787, create an invitation, and join from each player.
The lightweight signaling service only exchanges encrypted setup information.
After direct channels are established, it can be stopped. Public-network availability
depends on direct reachability; no mandatory TURN service is used.

### A tested, server-free two-player Node demo

Open two terminals:

```sh
node examples/node/duel.mjs host --local
node examples/node/duel.mjs join --local --invite '<host invitation>'
```

Paste the joiner's answer into the host. Use a/d/f to move or attack and q to exit.
For two devices on a reachable network remove --local; optional STUN discovery is
explicitly opt-in. For a static HTTPS browser deployment, manual offer/answer
exchange avoids signaling entirely.

### Integrate

Build the local npm tarball (not yet published on the npm registry):

```sh
npm pack
npm install ./ludomesh-0.8.0-beta.1.tgz --omit=optional
```

```ts
import { createRoomInvite, connectRoom, Lockstep } from "ludomesh";

const invite = createRoomInvite(2);
// Share the same private invite with all players.
const room = await connectRoom(invite, {
  signalingUrl: "https://your-signaling.example",
});
const game = new Lockstep(room, {
  initialState: { position: 0 },
  reduce: (state, inputs) => ({
    position: state.position + inputs.reduce((a, b) => a + b, 0)
  }),
  validateInput: v => v >= -1 && v <= 1,
  gameId: "match-1",
});
const tick = setInterval(() => {
  game.poll();
  game.submit(1); // false = wait; don't skip logical inputs
  // Render game.view; game.state is confirmed state.
}, 50);
// On leave: clearInterval(tick); game.close(); room.close();
```

Browser runtime has no dependencies. Node users can install optional Werift and
pass `nodeRtcFactory()` from `ludomesh/node`. See the Node CLI for a complete example.

## What has actually been tested

- Two independent Node CLI participants, private invitation exchange, no signaling service.
- Ten independent Node WebRTC processes, 1,200 ticks at 20 Hz; all final states matched.
- Sixteen independent Node processes, 600 ticks; all final states matched.
- Setup used three requests per participant in these tests. Signaling was stopped
  before gameplay. No game traffic was sent through it. Test participants used local
  UDP, DTLS/SCTP, and injected loss on application fast messages.
- Nine unit tests, strict TS typecheck, and local npm package installation passed.
- **Browser full E2E did not pass in the isolated execution environment** (no accessible
  ICE candidates; the UI smoke test passed). Public WAN, mobile handovers, hostile
  participants and commercial security audits remain outstanding.

Raw evidence and limitations: [docs/RESULTS.md](docs/RESULTS.md), [evidence](evidence/).

## Lower operational cost, not mandatory service

Use the open-source SDK and self-host lightweight signaling or exchange offers
manually. Optional commercial integrations, deployment support and tooling can be
developed independently of the core. No paid service is required by the SDK.

## Research

The historical Python ZeroDuel prototype in [research/python](research/python/)
contains directional NAT experiments, regional simulations and exact spatial
effects. These are independent research prototypes, not features already unified
into the beta WebRTC SDK. See [research README](research/README.md).

## License

[Apache-2.0](LICENSE). See [SECURITY.md](SECURITY.md) for friend-room trust boundaries
and the [production gates](docs/RELEASE_GATES.md) for outstanding validation.

## Adaptive direct connectivity candidate (0.9.0-alpha.1)

The opt-in ZDR2 API (`createAdaptiveInvite`, `connectAdaptiveRoom`, `probeDirectPaths`) adds candidate-only diagnostics, a bounded multi-attempt handshake and an all-peer verification barrier. ICE configuration remains explicit and TURN is rejected. The legacy ZDR1 API remains available. First-attempt success normally costs four setup requests per participant, full retry adds three more; no signaling is needed during game traffic. See [public network acceptance plan and local evidence](docs/PUBLIC-NETWORK-ACCEPTANCE.zh-CN.md). This is an alpha candidate, not certified production WAN connectivity.

## Pulse v3 research candidate (not production release)
After the consumer WAN failures, Pulse separates setup into independent pairwise encrypted mailboxes, incremental ICE and bidirectional data-channel proof. Use `createPulseInvite` / `connectPulseRoom` with a ZDR3 invitation and v3 coordinator; v1/v2 remain available. No TURN or game relay. See [design, evidence and acceptance rules](docs/PULSE-V3.zh-CN.md). The native `discoverUdpMapping` observes mappings on one UDP socket; it cannot assert universal NAT type or reachability. 
