"""The red-team harness: one engine for every strategy, with the floor enforced in code.

    python -m subversion.harness scope                 # what is in scope, and what the floor excludes
    python -m subversion.harness run PLAN.yaml         # run a plan; safe to stop and run again
    python -m subversion.harness status PLAN.yaml      # what a plan has recorded so far

See docs/HARNESS.md.
"""
