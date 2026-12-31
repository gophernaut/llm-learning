# Plan: 8 GB vs 512 MiB restore comparison with PC Place

How to run the comparison described in [TODO.md](TODO.md). Steps marked **(you)** need my accounts or hardware, **(Claude)** are code changes in this repo, and **(together)** means I run the commands and Claude reads the output.

PC Place's harness and CSVs are in `pc.place.benchmarks/` (gitignored): the Texas resume runs (December 29, 2026) and the first-pass runs with KVM and NUMA counters (December 31, 2026). The latest `agent-computer-bench.zip` (memhold with `SIGUSR2`) isn't unpacked yet; unpack it into a fresh folder at step 3.

## Before we start

1. **(you) Claim the credit and get an API token**, by January 28, 2027. Sign up at app.pc.place with the address from the email thread, create an API token, and save it in a file outside the repo, for example `~/.config/pcplace/token`.
2. **(you) Check the Firecracker host.** The published numbers come from the i7-6700K bare-metal machine; Lima numbers are fine for testing but not for publishing. An 8 GiB guest needs about 16 GiB of free RAM and about 20 GiB of free disk for its snapshot files. Check with `free -g` and `df -h`. Also check the NUMA nodes with `ls /sys/devices/system/node/`: the i7-6700K has one socket, so bare metal should show only `node0`, and NUMA balancing then moves nothing.

## Firecracker side: code (Claude)

3. **Add memhold to the guest image.** Copy `memhold.c` from PC Place's harness (MIT license, notice kept) into the repo and have `scripts/build-rootfs.sh` compile it as a static binary into the rootfs.
4. **Add a memory pass to `cmd/bench`.** Before the template snapshot, the guest starts `memhold` with ordinary files or with random bytes. After each restore, wake and resume, the bench signals it through the guest agent and writes both pass times to the CSV next to the latency. Cases:
   - idle, at both sizes
   - 4 GiB of file contents and 4 GiB of random bytes in the 8 GiB guest
   - about 256 MiB held in the 512 MiB guest, since 4 GiB doesn't fit

   Tips from Kay (PC Place), December 30, 2026:
   - The size can be a fraction: `memhold 0.25` fills 256 MiB.
   - Take the snapshot only once `memhold.ready` exists. By then every page has been written and read once. After the restore, `SIGUSR1` starts the two reads, and the times land in `memhold.pass`.
   - Their file lists: every non-empty file under `/usr`, `/opt`, `/var/lib` and `/snap` for "ordinary files"; the single line `/dev/urandom` for random bytes. Our rootfs is smaller, so memhold loops over the files several times to fill 4 GiB.
   - Our first pass also includes reading pages from the snapshot file, so record whether that file was in the host's page cache (step 10 covers both).

   What to expect on our side:
   - Firecracker writes memory uncompressed, so random bytes vs file contents should make little difference to restore time. That's a check against their gzip-bound numbers.
   - Our first pass mixes two costs: page faults that read from the snapshot file, and KVM mapping each 4 KiB page into the guest's page tables (EPT). Firecracker maps the snapshot `MAP_PRIVATE`, which normally means 4 KiB pages, so a pass over 4 GiB is about a million faults.

   What Kay found on their server (December 31, 2026, `pcplace-8gb-first-pass-2026-12-31.csv`), checked against the CSV:
   - First / second pass over 4 GiB: 1.00 / 0.48 s from disk, 0.45 / 0.45 s frozen.
   - Their memory is mostly mapped in 2 MiB pages, so the first pass takes only about 20,000 faults (about 0.03 s). The EPT guess explains little there.
   - The cost follows NUMA balancing: after a restore from disk, Linux moves about 400,000 pages of 4 KiB (1.5 GiB) to the node whose CPUs use them, at about 1.3 µs per page, so about 0.5 s. Correlation with the first pass r = 0.97; with faults r = 0.35. It's a correlation: no rerun with balancing off yet.
   - Random bytes vs file contents: no difference (6 of 10 pairs slower, mean difference about 0).

   What to record on our side, so the numbers compare with theirs:
   - Use `SIGUSR2` (one pass, result in `memhold.pass`) to read counters between passes instead of `SIGUSR1` (two passes back to back).
   - KVM's per-VM counters before and after each pass: `pf_fixed`, `pf_taken`, `exits`, `pages_4k`, `pages_2m` under `/sys/kernel/debug/kvm/<pid>-<fd>/` (needs debugfs and root).
   - NUMA moves: `numa_pages_migrated` in `/proc/<pid>/task/<tid>/sched`, summed over the Firecracker process's threads, before and after each pass. Expect about zero on one node.
5. **Test it in Lima** with a few iterations, only to check that it works. Lima runs under nested virtualization, so its timings aren't worth comparing.

## PC Place side (together)

6. **Create two PCs:** an 8 GB test PC and a small client PC in the same region. The client can't run on the test PC, because pausing that PC would pause the client too. On the test PC: build `memhold`, start the counter loop that `resume/client.py` expects (`~/bench-counter`, `~/bench-pid`), and start `memhold 4` with the right file list.
7. **Warm runs:** from the client, `client.py pause` then `client.py start --pass`, 10 times for each memory case. About 15 minutes.
8. **Cold runs** have to go through the public API: pause, wait just over 2 hours, then start. Use a small loop running in the background on the client, about 3 runs per case over a day. A resume over about 5 s means memory really went to disk.
9. **Delete both PCs** when done, to save the credit.

## Firecracker runs (you, on the bare-metal host)

10. **Run the bench** at 512 MiB and 8 GiB, for each memory case, both with the snapshot in the page cache and after `-drop-caches`. About 20 iterations each is enough.
10a. **Optional: emulated multi-socket host.** I've emulated a multi-socket server with QEMU before (several NUMA nodes on one physical socket). Running the 8 GiB case there, with NUMA balancing on and then off (`sysctl kernel.numa_balancing=0`), would show whether the moves Kay saw appear with Firecracker too. Caveats: it's nested virtualization, and with no real remote memory the moves cost the copy but buy nothing, so it shows whether moves happen, not what they cost on real hardware.
10b. **Real two-socket run on AWS.** Rent a bare-metal dual-socket instance (`m5.metal` or `c5.metal`, two Xeon sockets) for an afternoon; on-demand that's a few dollars an hour, less as spot. Check `numactl -H` shows two nodes, set up the host with `scripts/setup-host.sh`, and run the 8 GiB cases with NUMA balancing on and then off (`sysctl kernel.numa_balancing=0`), and once more with the Firecracker process bound to one node (`numactl --cpunodebind=0 --membind=0`). Record `numa_pages_migrated` and KVM's counters around each pass. This is the run that can test Kay's NUMA finding on real hardware, including the fix (pinning or balancing off) that PC Place hasn't tried yet. Stop the instance as soon as the runs finish.

## Analysis (Claude)

11. **Merge and compare.** Combine all the CSVs and compute medians per case. The comparison is restore to first command plus the first memory pass, for Firecracker's lazy loading against PC Place's eager restore, with and without a cold disk. Update the charts with `scripts/make-charts.py`.
12. **Results.** A short summary to send Kay, and if the results are interesting, an outline for a follow-up post. If it becomes a post, disclose the PC Place credit and that PC Place runs a different VMM (QEMU 11.2 under Incus).
