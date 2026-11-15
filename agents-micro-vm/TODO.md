# TODO

Planned source code and test enhancements.

## Tests and benchmarks

- **Deadline test in the restore benchmark.** Give a synthetic session an expiry enforced by the host. Hibernate it before the expiry and resume it after. The first request after resume must be rejected before it has any external effect. The expiry must follow the original session, so a new vsock connection or new VM identity doesn't reset it. Record both the original expiry and the host's decision at resume. This needs a host-side session deadline first, which doesn't exist yet. (From a reader comment on the article.)
