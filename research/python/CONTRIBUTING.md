# Contributing to ZeroDuel Constellation (research preview)

Research contributions should include a clear hypothesis, a matched workload,
the exact code/version/seed, both positive and negative results, and reproducible tests.
Do not claim real WAN behavior from loopback or packet-level simulation. Keep connectivity
setup, runtime external traffic, participant forwarding, and game application deadlines separate.

Local checks:

    python -m pip install -r requirements.txt
    python -m unittest discover -s tests -v
    python -m zeroduel.hotspot_sim --mode stripe --n 32 --trace 8,16,32,16,8 --loss .1 --cap 128

Please don't publish participant addresses, private keys or room invites.
A production transport needs independent security review, opt-in public resource use,
aggregate congestion control, bounded queues, protocol versioning, and explicit failure handling.
The project is currently privately delivered. The project owner must choose the public repository
and open-source license before release. Apache-2.0 or MIT are candidate licenses; no public release
is implied by the research archive.
