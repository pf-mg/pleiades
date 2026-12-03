# Specification — Pi embedded in PLEIADES Desktop (moved)

**Status:** copy removed on 2026-07-25 to eliminate duplication.

The canonical reference was `pleiades-harness/docs/embedded-pi-spec.md`. The `pleiades-harness/` folder was removed from this repository (the desktop client is now Rocket, at <https://github.com/agnoldo/rocket>); the canonical copy can still be recovered from Git history and should be maintained in Rocket.

This copy was 97 lines behind the canonical one. Among other things, it lacked the
**critical runtime constraint** verified in the implementation: Pi 0.80.x requires
Node ≥ 22.19, Electron 31 bundles Node 20.18, and the harness was therefore moved to
Electron 38 (Node 22.22). All of the content of this copy exists, intact, in the canonical one; nothing
was lost (the earlier history remains available through `git log -- docs/embedded-pi-spec.md`).

Documents that referenced this file should point to Rocket.
