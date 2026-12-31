# Contributing

Changes are accepted only through an approved task packet from the public
Harness Onion engineering repository. Before coding, confirm the packet's
repository, branch, predecessors, `allowedPaths`, exclusions, offline commands,
evidence, and rollback boundary.

Use one `codex/<packet-id>-<slug>` branch and one pull request per packet. Do not
combine refactors or future packet work. Acceptance runs on the owner-operated
verifier, which executes the packet's commands without a network and reports the
check `verify` on the pull request. That check must be green on the exact head
before merge. A change of a file under `ci/` also needs the owner's approval of
that head.

Source reuse is deny-by-default. Do not read or copy any warm-start checkout in
an implementation run. Report a needed public-contract, isolation, licensing,
destructive-data, or billing-boundary decision before changing it.

