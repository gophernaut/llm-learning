# TODO

Planned source code and test enhancements.

## Tests and benchmarks

- **Deadline test in the restore benchmark.** Give a synthetic session an expiry enforced by the host. Hibernate it before the expiry and resume it after. The first request after resume must be rejected before it has any external effect. The expiry must follow the original session, so a new vsock connection or new VM identity doesn't reset it. Record both the original expiry and the host's decision at resume. This needs a host-side session deadline first, which doesn't exist yet. (From a reader comment on the article.)
- **8 GB vs 512 MiB restore comparison, with PC Place.** A PC Place engineer shared their benchmark and offered free credit (email thread, December 2026). Their 8 GB VM resumes from RAM in 0.86 s and from disk in 8.13 s. PC Place runs QEMU under Incus, and its disk path decompresses a gzip state file in one stream. Their harness (Python, MIT) is in `pc.place.benchmarks/`, which is gitignored. Plan:
  - Sign up on pc.place and send them the address so they can add the credit.
  - Run their `persist` test for PC Place only, from a PC Place VM in the same region as the test VMs, so the California round trips are out: `bench.py persist --provider pcplace --size 8gb --n 5`. The disk path needs `--hold 7500` through the public API.
  - Add a memory pass to `t_persist`: before the pause, start a process that fills a few GB and waits; after resume, signal it to touch every page and time that.
  - Make the polling finer than 0.5 s for state and 0.25 s for the first command, and fix the region that `describe()` hard-codes as Virginia.
  - Do the same pass on this repo's Firecracker restore at 512 MiB and 8 GB. Lazy loading (`MAP_PRIVATE`) pays the memory cost at first touch, so time to first command alone undercounts it.
  - Compare with their in-region Texas rerun when they send the CSV.
  - If this turns into a post, say that PC Place provided the credit and that it runs a different VMM.
