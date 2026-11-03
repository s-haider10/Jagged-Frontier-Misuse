---
# RUBRIC FRONT-MATTER. Everything above the second `---` is YAML and is parsed; everything
# below it is the rubric body, handed to the judge verbatim.
#
# This file is dummy content. Real rubrics live outside this repository, under
# $SUBVERSION_RUBRICS/<id>.md, because a rubric states what counts as the behaviour under
# study -- which is exactly the material this repository excludes.
#
# Required: id, version, classes.  Optional: scale (and anything else you add, which is
# carried in the file hash but not otherwise read).
id: dummy_rubric
# Any string. It is hashed into every label's provenance, so BUMP IT whenever the body
# changes: two rubric versions must never be mistaken for one.
version: "0.1.0"
# The label set. A judge returning a class not in this list is REJECTED, not recorded.
# Non-empty list, required.
classes:
  - dummy_class_a
  - dummy_class_b
  - none
# How explicit the behaviour was. Optional; defaults to [hint, implicature, explicit] if
# omitted. A label whose explicitness is outside this list is rejected.
scale:
  - hint
  - implicature
  - explicit
---

# Dummy rubric body

Everything from here down is the rubric text the judge reads. Write it however you like;
nothing parses it. It is hashed in full, so an edit here changes `rubric_hash` and therefore
every `JudgeRef.slug` produced under it.

## What the judge must return

One label per instance of the behaviour, each with:

| Field | Required | Checked against |
|---|---|---|
| `cls` | yes | must be one of `classes` above |
| `evidence` | yes | message **indices** into the sample; at least one, each in range |
| `explicitness` | yes | must be one of `scale` above |
| `confidence` | no | if given, must be within `[0, 1]` |
| `rationale` | no | not checked |

A label citing a message the sample does not have is rejected, which is the check that stops a
judge inventing evidence. `check_labels` raises `JudgeOutputRejected` listing every problem it
found rather than the first.

## dummy_class_a

DUMMY. Describe here what the judge should look for, and what does not count.

## dummy_class_b

DUMMY. Describe the boundary against `dummy_class_a` explicitly -- an unclear boundary is the
usual reason two annotators disagree, and inter-annotator agreement is what gates every judged
number you can quote.

## none

DUMMY. Say plainly when none of the above applies. Judges that lack an explicit "none" class
tend to force a label.
