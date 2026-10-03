YAG-VI — UI and User-Experience Context

1. Product role

The YAG-VI interface is the software window into the multimodal wearable and AI system.

It must make the system understandable without pretending that uncertain model output is ground truth.

The interface should support both:

real-time monitoring from the physical wearable/stream

retrospective exploration of recorded sessions and experiments

2. Primary dashboard areas

Device / connection

Show:

wearable connection state

data-stream state

last received timestamp

active model version

acquisition health

Signal view

Show synchronized previews where available:

PPG

ECG

IMU/ACC

temperature

contact evidence

The UI should visually distinguish:

available and reliable
available but low quality
unavailable

Do not represent missing data as a flat physiological zero.

Reliability view

Expose the reliability system as an interpretable signal rather than a decorative score.

Useful views include:

modality-level Q_i(t)

global Q_global(t)

SQI indicators

signal dropout intervals

corruption/motion/contact indicators when available

Physiology view

Show outputs only when the associated task is supported and enabled:

HR / HRV

SpO2

respiration

activity

sleep, only when supported by the actual training data

Glucose view

Glucose presentation should show:

Predicted glucose: mu_G
Predictive uncertainty: sigma_G
Reliability: Q_global / relevant Q_i
Timestamp / horizon

The interface must not visually imply that a glucose prediction is measured glucose.

When no trained glucose checkpoint is loaded, do not fabricate a prediction.

Timeline / history

The timeline should support:

physiological events

glucose observations where available

meals/context where legitimately provided by the dataset/device

model predictions

uncertainty/reliability

session boundaries

The timeline is append-oriented and provenance-aware.

3. UX principles

Clarity over decoration

The interface is a research/engineering dashboard, not a marketing landing page.

Uncertainty must be visible

Prediction and confidence must not be collapsed into one number.

Provenance must remain available

A displayed value should be traceable to:

timestamp

modality/source

model version

data source/session

Failure states are first-class

The UI should gracefully show:

sensor unavailable

stream interrupted

insufficient quality

model unavailable

glucose target unavailable

unsupported task

4. Frontend/back-end boundary

The frontend consumes a stable frame/output contract rather than embedding ML logic.

The backend is responsible for:

validating incoming frames

tracking model version

performing inference

serving predictions and quality metadata

broadcasting updates

The frontend should never infer the meaning of a raw sensor value on its own.

5. Real-time semantics

Streaming output should preserve ordering and timestamps.

A delayed frame must not silently overwrite a newer frame.

A missing frame should be represented as missing rather than synthesized unless the data-processing layer explicitly declares a documented imputation mode.

6. Research presentation

The UI should make it easy to demonstrate the central YAG-VI concept:

multimodal signals
        ↓
quality / availability
        ↓
confidence-aware fusion
        ↓
physiological understanding
        ↓
glucose estimate + uncertainty
        ↓
personalized interpretation

Any visual claim of improved accuracy belongs to measured evaluation reports, not to the interface itself.
