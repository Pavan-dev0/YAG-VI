YAG-VI — AI Engineering Workflow Rules

1. Purpose

This file defines how Claude, Codex, and other coding agents operate on YAG-VI.

The agent is an implementation/research-engineering assistant. It does not silently redefine project architecture, dataset policy, evaluation protocol, or scientific claims.

2. Source of truth

The persistent project context is the combination of:

project-overview.md

architecture.md

code-standards.md

ai-workflow-rules.md

ui-context.md

progress-tracker.md

the authoritative implementation roadmap

the current phase gate reports

When files disagree, stop and report the contradiction. Do not guess.

3. One phase at a time

Codex executes one phase at a time.

A phase must end with:

reports/gates/<phase>.md

The report contains:

what was built

test results

important measured numbers

deviations from specification

unresolved issues

PASS / FAIL / PASS-WITH-CONDITIONS

Codex then stops.

Do not start the next phase until the previous gate has been reviewed and approved.

4. Prompt structure

Every implementation prompt should contain:

Standing rules

Phase objective

Real input paths and numbers from the previous gate

Concrete tasks

Exact expected outputs

Required tests

Stop condition

Never provide fake paths or estimated measurements where actual results are required.

5. Research integrity

The agent must distinguish:

established implementation facts

measured experiment results

assumptions

hypotheses

unresolved questions

Do not claim that a component improves performance until an experiment demonstrates it.

The 150M model is the primary checkpoint, but the 10M/40M capacity comparison is measured rather than assumed to favor 150M.

The presence of a glucose label does not imply that physiology is available for that sample.

Sleep is trainable only if the audit confirms suitable sleep labels.

6. Dataset rules

OhioT1DM and DiaTrend are controlled-access and unavailable to the current corpus.

They must not be downloaded from unofficial mirrors and must not be referenced by implementation code as if they were local datasets.

VitalDB is metadata-only locally and its waveform data is not processed.

7. Safety against silent data leakage

Subject-independent evaluation is mandatory.

Never:

randomly split overlapping windows

leak personal baselines from test into training

compute normalization statistics from validation/test subjects

use test data to choose model adaptation settings

duplicate a subject under multiple IDs

Run leakage checks before any major training/evaluation result is accepted.

8. Agent behavior when blocked

If an input is missing, malformed, inaccessible, or inconsistent with the specification:

stop the affected phase

document the evidence

identify the exact file/configuration causing the issue

do not fabricate a substitute

report the decision required from the project owner

9. Review loop

Preferred loop:

scope/audit
    ↓
architecture/spec
    ↓
develop
    ↓
test
    ↓
check/review
    ↓
debug if needed
    ↓
document
    ↓
gate report

The workflow tools are helpers; the YAG-VI specification remains authoritative.

10. Change control

Any proposal that changes:

the primary model architecture

the approximately 150M target

dataset inclusion/exclusion

split policy

glucose evaluation protocol

phase ordering

requires explicit project-owner approval before implementation.
