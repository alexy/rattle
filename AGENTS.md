# Working with this repository

Rattle is a Rust-like language whose contracts and proofs are written in AnTT, a proof assistant. Neither is Rust, Lean or Agda, so read the matching skill before you write any.

| To write | Read |
|---|---|
| Rattle code, contracts or proofs (`.rt` files, `specs/`, `proofs/`) | [skills/rattle/SKILL.md](skills/rattle/SKILL.md), then the one below |
| AnTT definitions or proofs (`.antt` files) | [skills/antt/SKILL.md](skills/antt/SKILL.md) |

The compiler has to be [built from source](rattle/README.md#building-from-source) first, which takes hours. Check for `rattle/build/rattle` before you start that.

## AnTT verification

Run both AnTT kernels in parallel whenever the machine can accommodate them. Build the cache once, freeze it read-only and start separate `antt-core --kernel new` and `antt-core --kernel proved` processes on that same cache. The pinned checker runs `--kernel both` sequentially. Increasing `-j` alone does not overlap the kernels.

Reserve at least two CPU workers per active pair and use the available cores across independent batches. Budget for both processes, concurrent elaboration and peak memory. Reduce simultaneous batches first if memory is tight. Use a serial fallback only when necessary and record why. Measure elapsed time before claiming a speedup.

Use identical proof limits, native extensions and axiom policy for both kernels. Require both to exit successfully, report the expected item count and zero omissions, and leave the cache unchanged. A missing, interrupted or failed kernel leaves the batch unverified.
