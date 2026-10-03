YAG-VI — System Architecture

1. End-to-end architecture

                         YAG-VI SYSTEM

┌─────────────────────────────────────────────────────────────────┐
│                     PHYSICAL WEARABLE                           │
│  PPG / ECG / IMU-ACC / Temperature / Contact evidence          │
└──────────────────────────────┬──────────────────────────────────┘
                               │
                               │ acquisition + timestamps
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│                 EMBEDDED ACQUISITION LAYER                      │
│                     ESP32-S3 + firmware                         │
│  sampling • buffering • timestamping • health checks • BLE      │
└──────────────────────────────┬──────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────┐
│                    SOFTWARE INGESTION LAYER                      │
│  streaming input • frame validation • persistence • WebSocket   │
└──────────────────────────────┬──────────────────────────────────┘
                               │
                  ┌────────────┴─────────────┐
                  ▼                          ▼
        ┌──────────────────┐       ┌──────────────────┐
        │ Canonical data   │       │ Real-time        │
        │ / training data  │       │ dashboard        │
        └────────┬─────────┘       └──────────────────┘
                 │
                 ▼
      quality • synchronization • masks
                 │
                 ▼
┌─────────────────────────────────────────────────────────────────┐
│                 YAG-VI MULTIMODAL MODEL                         │
│                                                                 │
│ PPG encoder ─┐                                                   │
│ ECG encoder ─┼─> embeddings + availability + learned Q(t)       │
│ IMU encoder ─┤                                                   │
│ TEMP/contact ┘                                                   │
│                                                                 │
│       custom reliability-conditioned Transformer                │
│       hierarchical temporal representation                      │
│                                                                 │
│  ┌───────────────┬──────────────┬─────────────┐                 │
│  │ physiological │ reliability  │ glucose     │                 │
│  │ task heads    │ / uncertainty│ estimation │                 │
│  └───────────────┴──────────────┴─────────────┘                 │
└─────────────────────────────────────────────────────────────────┘
                 │
                 ▼
       backend inference API / stream
                 │
                 ▼
          React dashboard / app

2. Hardware architecture

The hardware layer is a wearable acquisition system whose purpose is to collect synchronized physiological and contextual signals and transmit them to the software stack.

Core embedded controller

ESP32-S3 is the acquisition/communication controller for the primary research wearable path.

Responsibilities:

sensor acquisition

timestamping

buffering

packet framing

transport over BLE/Wi-Fi as required

basic device-health checks

communication with the host software

The ESP32-S3 does not run the full approximately 150M teacher model. The teacher is intended for workstation/cloud-style GPU inference/training. A later distilled/quantized student can be considered for deployment.

Sensor modalities

The architecture is designed around:

PPG

ECG

IMU/accelerometer

temperature

contact-related evidence

Exact sensor part numbers are implementation-specific and must be recorded in the hardware configuration once fixed. Do not invent a sensor mapping merely from a dataset name.

Hardware data contract

Every emitted sample/frame should preserve:

device timestamp

modality

channel

value

native sampling information

availability

packet/frame provenance

Sensor dropout must remain distinguishable from a low-quality but present signal.

3. Data architecture

Raw data is immutable:

data/raw/          ← read-only source data

data/interim/       ← temporary/normalized intermediate artifacts

data/canonical/     ← canonical representation

data/splits/        ← frozen subject-level manifests

data/corpus/        ← training/evaluation shards
reports/             ← audits, gates, evaluation
runs/                ← experiment outputs
checkpoints/         ← model checkpoints

Each derived artifact records input hashes, configuration hash, code commit, seed, and creation time.

4. Canonical signal model

A canonical signal representation preserves native sampling and provenance.

Conceptual fields:

source_dataset
global_subject_id
session_id
modality
channel
timestamp
value
unit
native_sampling_rate
availability
quality/SQI metadata
source_file

Availability M_i(t) and reliability Q_i(t) are distinct concepts.

M_i(t)=0: modality is unavailable.

M_i(t)=1 with low quality: modality exists but is unreliable.

A missing modality is never encoded as a real zero-valued physiological signal.

5. Multimodal model

The primary model is a custom encoder-only, bidirectional multimodal Transformer.

Modality branches

PPG and ECG receive dedicated waveform encoders. IMU/ACC receives a motion-oriented encoder. Temperature and contact-related information use lightweight branches appropriate to their low rate and semantic role.

Branches produce evidence/embeddings for fusion. They are not assumed to independently produce glucose estimates that are simply averaged.

Reliability-conditioned attention

For attention:

Q = X W_Q
K = X W_K
V = X W_V

S_ij = Q_i K_j^T / sqrt(d)

S'_ij = S_ij + beta * log(Q_j + epsilon)

M_j = 0  ->  S'_ij = -infinity

Attention = softmax(S') V

The exact reliability formulation remains experimentally defined by the data and calibration studies.

Reliability evidence

Reliability can use:

handcrafted signal-quality evidence

reconstruction residuals

motion evidence

contact evidence

cross-modal consistency

task-error relationships during calibration

The learned Q value is not identical to predictive uncertainty sigma_G.

Temporal hierarchy

The model represents information across:

beat → window → session → trajectory

with quality-aware aggregation and state carry where applicable.

Training objectives

Pretraining includes masked/corrupted-input reconstruction and modality dropout. Supervised stages introduce physiological tasks and glucose learning.

6. Glucose estimation

The glucose head predicts:

mu_G      = predicted glucose mean
sigma_G   = predictive uncertainty

Heteroscedastic probabilistic loss is used where appropriate.

Glucose timestamp alignment and CGM lag policy are handled explicitly in the glucose protocol rather than by rewriting the source timestamps.

The model must be evaluated against:

population mean baseline

per-subject mean baseline

supervised baselines

uncertainty/calibration metrics

selective prediction based on Q and/or sigma

7. Personalization

Population-to-person adaptation uses a personal baseline:

D_t = (x_t - mu_u) / (sigma_u + epsilon)

with small adapter parameters rather than retraining the whole model.

High-reliability observations can have greater influence during adaptation, but this is evaluated rather than assumed.

8. Software architecture

The software stack is divided into:

Data engineering

dataset adapters

schema definitions

canonical storage

synchronization

SQI/reliability evidence

split manifests

corpus builder

Model/training

from-scratch primitives

model configuration

modality encoders

fusion

temporal model

task heads

training harness

checkpoints

experiment tracking

Backend

stream ingestion

frame validation

inference service

model versioning

persistence

WebSocket/stream transport

API boundary for the dashboard

Frontend

wearable status

signal previews

modality availability

quality/reliability display

physiological outputs

glucose mean and uncertainty

timeline/history

model/version metadata

9. Deployment architecture

The full approximately 150M model is the primary research model and may run on a GPU-backed host.

The wearable is an acquisition and communication endpoint.

A later deployment path derives a smaller student model through distillation and quantization and measures accuracy, memory, latency, and reliability-calibration degradation.
