# Update pipeline recovery

This patch is based on main at `9f1a264`. It has not been merged or run against production.

- Preparation supports both flat and split upstream updater modules, preserves macOS's quit-first option, and uses the exact pinned Craft UI/Host/Theme packages rather than creating duplicate Rust types.
- Only successful preparation jobs get build jobs. A retry of an identical partial release builds only missing platforms. The publisher checks all existing artifact digests in all three releases before appending anything. Existing installers are never overwritten by a repair.
- VectorCraft prints separate macOS architecture/packaging durations and gets additional time without increasing the other apps' limits.
- The latest launcher and any apps that require upstream's signed catalog stay on their previous releases. Do not remove signature checks to make the builds pass. The remaining migration is to publish a fork-owned signed catalog, pin the fork public key and test rejecting a wrong key, tampered catalog and wrong asset digest before publishing.

## No-publish tests

```bash
python3 -m unittest discover -s tests -v
actionlint .github/workflows/update.yml .github/workflows/update-tests.yml
```

The Python tests simulate the GitHub release API. The real hosted macOS build, full platform packaging, and signed-catalog deployment are not verified. Do not dispatch the production updater or push this patch to main just to test it; main pushes can publish assets.
