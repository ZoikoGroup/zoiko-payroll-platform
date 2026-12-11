# Decision: Super Admin self-approval is intentional (2026-12-11)

**Status:** deliberate reversal of part of the 2025-11-25 "Gate Removal" decision. Not an oversight.

## Decision
The owner confirmed that the Super Admin who proposes a release gate, jurisdiction activation or
worker tax profile change may also approve it. We do **not** require a different Super Admin.

Applies to: Japan, New Zealand, Poland, Malaysia, South Africa and Belgium.

## What this reverses
The Nov 25 Gate Removal decision included a "second, different Super Admin must approve" requirement.
That requirement is withdrawn for the six countries above. Existing gate documents and runbooks for
those countries that still mention a second approver describe the earlier position and are superseded
by this note. They have not been edited.

## Rules for anyone touching this
- Do **not** add a "different approver" check to "fix" self-approval. It is intended behaviour.
- Self-approval is still recorded in the audit trail (who proposed, who approved, when).
- Changing this needs a new owner decision, recorded here.

## Unchanged
Other gates (golden fixtures, pack activation checks, G1 evidence) are not affected.
