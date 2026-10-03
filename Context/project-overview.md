YAG-VI — Project Overview

1. Project identity

YAG-VI — Confidence-Aware Multimodal AI for Personalized Wearable Physiological Monitoring and Non-Invasive Glucose Estimation.

YAG-VI is an end-to-end research system that combines a physical wearable acquisition layer, multimodal physiological signal processing, a from-scratch multimodal Transformer, confidence/reliability modelling, glucose estimation with predictive uncertainty, personalization, and a software interface for real-time and retrospective monitoring.

The project is not only a neural-network model. The complete system spans:

wearable sensing and signal acquisition

embedded firmware and communication

raw-data ingestion and dataset engineering

canonical multimodal data representation

signal quality and reliability estimation

synchronization, subject-level splitting, and corpus construction

self-supervised and supervised model training

glucose estimation, uncertainty, and personalization

evaluation, ablation, cross-dataset validation

backend inference and frontend visualization

eventual teacher-to-student distillation for practical deployment

2. Primary research objective

Build a multimodal model that can reason jointly over wearable physiological signals rather than treating each modality as an isolated glucose predictor.

The central YAG-VI idea is confidence-aware fusion: modality availability and signal reliability are explicit inputs to the model so that missing, degraded, noisy, or unfamiliar measurements can influence attention and aggregation appropriately.

The model should estimate:

physiological auxiliary variables when labels exist

glucose mean mu_G

glucose predictive uncertainty sigma_G

modality and global reliability quantities Q(t)

personalized deviations relative to an individual's baseline

3. Locked model direction

The primary research target is approximately 150M parameters.

The earlier 300–500M idea has been rejected as the default target. Capacity is still measured empirically using approximately 10M, 40M, and 150M versions of the same architecture and corpus. The approximately 150M checkpoint remains the primary model; the best smaller checkpoint is carried alongside as a control.

The model is built from scratch:

no pretrained Transformer weights

no Hugging Face Transformer model

no nn.Transformer

no nn.MultiheadAttention

no packaged attention implementation in model code

Core components include:

custom Q/K/V attention

multi-head attention

availability masking

reliability-conditioned attention

RMSNorm

RoPE

residual connections

SwiGLU/FFN configured from the measured parameter budget

modality-specific encoders

reconstruction/corruption objectives

hierarchical temporal modelling

auxiliary physiological heads

glucose mean and predictive uncertainty

lightweight personalization adapters

4. Data strategy

No single public dataset contains every required modality and target. YAG-VI therefore uses a dataset ecosystem with distinct roles:

large physiological pretraining

physiological supervision

glucose-linked learning

held-out cross-dataset validation

The currently available local corpus contains:

PPG-DaLiA

WESAD

MHEALTH

BIDMC PPG and Respiration

D1NAMO

CGMacros

PhysioCGM raw cohort

HUPA-UCM

BIG IDEAs Lab v1.1.3

VitalDB is metadata-only locally. OhioT1DM and DiaTrend are controlled-access and are excluded from the current corpus; unofficial copies must not be used.

The raw datasets are the immutable source of truth. All preprocessing produces derived/intermediate data elsewhere.

5. Complete research lifecycle

The authoritative technical lifecycle is:

Stage A — Data engineering

A0 repository/environment/raw-data protection
A1 dataset registry/provenance
A2 raw data audit
A3 canonical representation
A4 streaming adapters
A5 data quality and SQI annotation
A6 synchronization
A7 frozen subject-level splits
A8 windowing/tokenization specification
A9 training corpus builder
A10 corpus audit → G1

Stage B — Model foundation

B1 from-scratch Transformer primitives
B2 configuration and exact parameter calculator → G2
B3 modality encoders and availability masks
B4 reliability-conditioned fusion
B5 reconstruction/corruption/Q modules
B6 hierarchical temporal model
B7 task heads
B8 end-to-end model gate

Stage C — Pretraining

C1 self-supervised objective suite and training harness
C2 approximately 10M proving run
C3 approximately 10M/40M/150M capacity ladder → G3
C4 full-scale approximately 150M pretraining

Stage D — Physiological supervision and reliability

D1 physiological supervision
D2 reliability learning and calibration
D3 reliability-conditioned temporal inference

Stage E — Glucose and personalization

E1 glucose protocol and baselines
E2 glucose adaptation experiments
E3 glucose uncertainty and evaluation
E4 personalization

Stage F — Evaluation

F1 ablation matrix
F2 cross-dataset/cross-device evaluation
F3 statistical analysis and reporting

Stage G — Integration and deployment

G1 real-checkpoint integration
G2 distilled/quantized student
G3 final integrated checkpoint and release

Each phase is executed independently and terminates in a gate report before the next phase begins.

6. Success criteria

YAG-VI is successful only if its conclusions are supported by measured experiments rather than architecture claims alone.

The project must demonstrate, where supported by the data:

reproducible dataset provenance

subject-independent evaluation

explicit handling of missing modalities

measurable relationship between Q(t) and prediction error

uncertainty that is evaluated independently from reliability

glucose results compared against meaningful baselines, including population mean and per-subject mean

comparison of model capacities

cross-dataset generalization

ablations that show where each architectural contribution matters

a real integrated checkpoint and reproducibility package
