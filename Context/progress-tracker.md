YAG-VI — Progress Tracker

1. Current project state

This file records the persistent state of the overall project. It is not a deadline tracker and does not redefine the technical roadmap.

Current data acquisition status

Dataset

Status

Notes

PPG-DaLiA

COMPLETE

Locally available; raw archive and extracted recordings exist.

WESAD

COMPLETE

Raw archive available.

MHEALTH

COMPLETE

Raw archive available.

BIDMC PPG and Respiration

COMPLETE

Raw archive available.

D1NAMO

COMPLETE

Downloaded and integrity verified.

CGMacros

COMPLETE

Downloaded and SHA256 verified.

PhysioCGM

COMPLETE

All 10 RAW cohort archives downloaded; processed archives intentionally excluded.

HUPA-UCM

COMPLETE

Downloaded.

BIG IDEAs Lab v1.1.3

COMPLETE

ZIP integrity verified, SHA256 verified, extracted, zero-byte check passed.

VitalDB

METADATA ONLY

Metadata CSVs only; waveform archive intentionally excluded.

OhioT1DM

EXCLUDED

Controlled access; not locally available.

DiaTrend

EXCLUDED

Controlled access; not locally available.

2. Locked technical decisions

Primary model target: approximately 150M parameters.

Capacity ladder: approximately 10M / 40M / 150M on the same corpus.

150M remains the primary checkpoint.

Best smaller checkpoint is carried as a control.

Model built from scratch.

No packaged Transformer implementation.

Availability and reliability are separate concepts.

Learned Q(t) influences fusion/temporal reasoning.

Predictive uncertainty sigma_G is not the same quantity as reliability Q(t).

Subject-level splits are mandatory.

Raw data is immutable.

Sleep is trained only if the audit finds appropriate sleep labels.

Glucose evaluation includes a per-subject-mean baseline.

3. Research pipeline status

Stage A — Data engineering

A0  Repository/environment/raw protection       TODO
A1  Dataset registry/provenance                 TODO
A2  Raw data audit                              COMPLETE — PASS (`reports/gates/A2.md`; final A2g consolidation and final-core BIDMC reconciliation passed)
A3  Canonical representation                    TODO
A4  Streaming adapters                          TODO
A5  Data quality / SQI                          TODO
A6  Synchronization                             TODO
A7  Frozen subject-level split manifest         TODO
A8  Windowing/tokenization specification        TODO
A9  Training corpus builder                     TODO
A10 Corpus audit → G1                           TODO

Stage B — Model foundation

B1  From-scratch Transformer primitives         TODO
B2  Parameter-budget calculator → G2            TODO
B3  Modality encoders + availability masks      TODO
B4  Reliability-conditioned fusion              TODO
B5  Reconstruction + corruption + Q             TODO
B6  Hierarchical temporal model                 TODO
B7  Task heads                                  TODO
B8  End-to-end model gate                       TODO

Stage C — Pretraining

C1  Self-supervised objectives + harness        TODO
C2  ~10M proving run                            TODO
C3  Capacity ladder → G3                        TODO
C4  Full ~150M pretraining                     TODO

Stage D — Physiology + reliability

D1  Physiological supervision                   TODO
D2  Reliability learning/calibration            TODO
D3  Reliability-conditioned temporal inference  TODO

Stage E — Glucose + personalization

E1  Glucose protocol + baselines                TODO
E2  Glucose adaptation experiments              TODO
E3  Glucose uncertainty/evaluation              TODO
E4  Personalization                             TODO

Stage F — Evaluation

F1  Ablation matrix                             TODO
F2  Cross-dataset/device evaluation             TODO
F3  Statistical analysis/reporting              TODO

Stage G — Integration/deployment

G1  Real checkpoint integration                 TODO
G2  Distilled/quantized student                 TODO
G3  Final integrated checkpoint/release          TODO

4. Gate state

Gate

Requirement

Status

G1

Corpus audit approved; token budget/tasks/ladders fixed

NOT STARTED

G2

Analytic and measured parameter counts agree; official model size recorded

NOT STARTED

G3

Capacity ladder measured; 150M remains primary; smaller control retained

NOT STARTED

5. Current immediate engineering objective

Start with the data-engineering foundation and establish a reproducible, immutable, auditable dataset layer before expensive model training.

The first useful outputs are:

raw-data protection

dataset registry

actual dataset audit

canonical schema

streaming adapters

quality/SQI tracks

synchronization metadata

frozen subject-level splits

tokenization specification

training corpus

corpus audit

6. Update protocol

After every completed phase, update this file with:

phase status

gate result

checkpoint/artifact path

key measured numbers

unresolved issues

Do not mark a phase COMPLETE because code merely exists. Mark it complete only when its gate report passes.
