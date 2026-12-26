# ClaimLens

Assesses vehicle damage claims by checking a repair bill against photos of the damage.

## Language

**Claim**:
One request for payment, made of photos of a damaged car and one repair bill.

**Claim State**:
Where a claim is in its lifecycle: submitted, assessing, in review, decided, refused or failed.
_Avoid_: Status, outcome

**In Review**:
The state of a claim that is paused until a reviewer decides it. It is not a decision.
_Avoid_: Needs review (as an outcome)

**Failed**:
The state of a claim whose assessment stopped on a technical fault. It says nothing about the claim's merit.
_Avoid_: Rejected, error

**Decision**:
The final approval or rejection of a claim, with who made it (the system or a reviewer) and why.
_Avoid_: Result, verdict, outcome

**Bill Line**:
One charge on the repair bill, checked on its own against the photos.
_Avoid_: Item, charge

**Part**:
One of the 21 car parts the detectors can find. In a claim each is damaged, undamaged or not found.

**Damage**:
A visible fault of one kind, such as a dent or a scratch, found in an area of a photo.

**Detections**:
The parts and damage found in a claim's photos. They are evidence for findings, not findings.

**Finding**:
The conclusion on one bill line: supported, linked, unsupported or unexplained.
_Avoid_: Line decision, line status

**Supported**:
The finding that the damage behind a bill line is visible in a photo.

**Linked**:
The finding that a bill line is not visible itself but normally goes with a named supported line.
_Avoid_: Implied, indirect

**Unsupported**:
The finding that the photos clearly show the billed part and it is undamaged.

**Unexplained**:
The finding that nothing in the photos or the bill accounts for a bill line.
_Avoid_: Unknown, suspicious

**Disputed Line**:
A bill line on which the system's own evidence conflicts or is unclear. It does not mean the claimant objects.
_Avoid_: Disputed claim, contested

**Re-check**:
A second, independent look at the photos for a disputed line. It settles the line unless it cannot tell.
_Avoid_: Appeal, second opinion

**Reused Photo**:
A photo whose same original already appears in a different claim, even if cropped, resized or recompressed.
_Avoid_: Duplicate, similar photo

**Repeated Photo**:
The same photo appearing more than once within one claim. It is harmless and counted once.
_Avoid_: Duplicate

**Recommendation**:
The system's suggested decision, with its evidence, given to a reviewer. It never decides the claim.
_Avoid_: Auto-reject

**Refused**:
The state of a claim whose photos or bill cannot be assessed at all, so the claimant must upload again. It is not a decision.
_Avoid_: Rejected, refused upload

**Correction**:
A reviewer's replacement for a finding, kept beside the system's original.
_Avoid_: Override, edit

**Reviewer**:
The person who decides a claim that is in review.
_Avoid_: Adjuster, admin, operator
