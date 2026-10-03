YAG-VI — Code Standards

1. Core engineering rules

Python is the primary language for data engineering and ML.

Use clear package boundaries and avoid dataset-specific logic leaking into shared code.

Use pathlib for filesystem paths.

Use type hints for new code.

Prefer small composable functions and classes.

Keep configuration separate from implementation.

Make execution deterministic given a seed wherever practical.

Use structured logging for long-running jobs.

Avoid hidden global state.

2. Raw-data protection

data/raw is immutable.

Never:

delete raw files

rename raw files

move raw files

overwrite raw files

reformat raw files

write generated output into raw directories

All processing output belongs in data/interim, data/canonical, data/splits, data/corpus, reports, runs, or checkpoints.

Run the raw-data verification tool at the beginning and end of every data phase.

3. Resource constraints

The local development machine has approximately 8 GB system RAM and a 4 GB GTX 1650-class GPU.

Therefore:

never load multi-GB datasets entirely into memory

stream large CSV/array files

use chunked reading

avoid unnecessary copies

profile memory before large transformations

reserve heavy 150M training for suitable GPU compute

design training to checkpoint/resume across limited compute sessions

4. Data correctness

Never silently:

drop samples

interpolate missing values

impute physiological values

convert missing modalities into zeros

change timestamps

resample without documenting the operation

Flag problems and preserve provenance.

All normalization statistics used by the model must be calculated from training subjects only.

5. Dataset adapters

Every adapter should be:

read-only against raw data

deterministic

idempotent

resumable when practical

independently testable

traceable to exact source files

The adapter must record unknowns rather than guessing.

6. Splitting

Splits are subject-level.

Never randomly split overlapping windows across train/validation/test.

For glucose and personalization experiments, all days/windows belonging to a subject stay within one designated split unless the protocol explicitly defines a separate within-subject temporal split.

Cross-dataset holdouts are frozen once selected.

7. Model implementation restrictions

Do not use:

pretrained Transformer weights

Hugging Face Transformer models

torch.nn.Transformer

torch.nn.MultiheadAttention

packaged attention/Transformer implementations in model code

Implement the required operations explicitly:

Q/K/V projections

scaled dot-product attention

multi-head attention

masks

RoPE

RMSNorm

residual blocks

SwiGLU/FFN

Reference implementations may exist in tests for numerical checking; they must not become the production model implementation.

8. Parameter accounting

The official parameter count is the count measured from the instantiated implementation:

sum(p.numel() for p in model.parameters())

The analytic parameter calculator must agree exactly with the measured count.

The FFN convention and dimension must be explicit configuration fields because the matrix count materially changes the model size.

9. Testing

Every new component requires tests appropriate to its risk.

At minimum:

shape tests

mask tests

deterministic-seed tests

gradient-flow tests for ML modules

numerical reference tests for custom attention

serialization/deserialization tests

corruption/missing-data tests

provenance tests for data processing

For model changes, maintain an overfit-one-batch test.

10. Experiment provenance

Every artifact should record:

input data hashes
configuration hash
code commit
random seed
creation time
model version

Never overwrite an experiment result silently. New configurations create new experiment identities.

11. Documentation

Each significant module should state:

what it does

inputs

outputs

assumptions

failure modes

provenance requirements

Scientific conclusions belong in reports, not in comments pretending that an untested assumption is a result.
