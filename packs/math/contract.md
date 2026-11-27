When you finish, write ./status.json with exactly these keys:

```json
{
  "status": "DONE | PARTIAL | BLOCKED",
  "summary": "one sentence",
  "deliverables": [{"path": "out/...", "description": "..."}],
  "verification": [{"check": "...", "result": "pass | fail | not_run", "detail": "..."}],
  "unfinished": [{"item": "...", "reason": "..."}],
  "needs_user": [{"item": "...", "reason": "..."}]
}
```

Rules:

- DONE: every required deliverable exists under ./out/ and passed your checks.
- PARTIAL: at least one REQUIRED deliverable (something the student actually hands in) is complete,
  but not all; list every missing part in "unfinished" with the reason.
- BLOCKED: no required deliverable could be completed to acceptable quality, or you cannot start;
  explain in "summary". Preparation material you produce (outlines, storyboards, plans, notes) does
  not count as a completed deliverable: if that is all you could produce, the status is BLOCKED and
  the material may still be listed under "deliverables" so the student can use it.
- "needs_user": things only the student can do (recordings, in-person work, real data, signatures,
  peer review, uploads, decisions about course rules).
- Paths in "deliverables" are relative to the current directory and must exist. They will be checked.
- A check you could not run is "not_run", never "pass".
