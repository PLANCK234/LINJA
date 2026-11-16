# `general` Pack

Fallback Prompt Pack for any assignment without a dedicated pack.

**Provenance:** drafted by an AI coding agent on 2026-11-16 and placed here at the project
owner's instruction ("you do everything"). It has **not yet been reviewed line by line by a
human**, which REQUIREMENTS §4.3 asks for. Review it before relying on it, then remove this note.

Changes so far, all driven by real M1 runs (docs/spikes/m1-acceptance.md):

- 0.1.1: preparation material (outlines, storyboards) no longer counts toward PARTIAL; if no
  required deliverable is complete the status is BLOCKED.

`contract.md` is appended to the Solver prompt verbatim; Main cannot change it. The orchestrator
checks `status.json` independently of what the contract asks for (ARCHITECTURE §7).
