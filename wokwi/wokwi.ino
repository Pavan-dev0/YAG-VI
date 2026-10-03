#include <Arduino.h>
#include <Wire.h>
#include <math.h>

// ============================================================
// YAG-VI - FINAL WOKWI HARDWARE SIMULATION FIRMWARE (v2)
//
// Purpose:
//   Validate the wearable sensing/data path before physical
//   hardware arrives.
//
// CHANGES FROM v1 (per code review):
//   1. PPG quality no longer compares against a fixed ground-truth
//      IBI. It now uses beat-to-beat interval STABILITY, which is
//      the only thing a real device can ever measure (a real
//      heart's true instantaneous HR is never known in advance).
//   2. Q_CONTACT is no longer a bare restatement of contactFiltered.
//      It now also reflects contact-reading STABILITY over time,
//      so a high-but-jittery contact reads lower than a high-and-
//      steady one. This is a deliberate design choice, not an
//      accident -- see calculateContactQuality().
//   3. Fixed a hardcoded "100.0f" that silently assumed the PPG
//      sample rate matched PPG_INTERVAL_MS. Now derived from the
//      named constant so changing the rate can't silently break
//      HR math elsewhere.
//   4. updateMultimodalQuality() is now rate-limited instead of
//      running unthrottled every loop iteration.
//   5. MPU6050's internal die temperature is now read and compared
//      against the skin NTC reading as a free plausibility cross-
//      check (no extra hardware cost -- the register was already
//      being read and discarded).
//   6. Added explicit TODO comments marking exactly what must be
//      recalibrated once real (non-simulated) FSR and NTC hardware
//      arrive, since Wokwi's proxies behave differently from the
//      real parts (FSR is non-linear; ESP32 ADC has real nonlinearity
//      near the rails).
//
// IMPORTANT (unchanged from v1):
//   PPG and ECG are software signal sources because the exact
//   wearable peripherals are not being emulated here.
//   Contact is explicitly a proxy, not a real FSR measurement.
//   Q values below are engineering/simulation surrogates, NOT
//   learned Q(t) and NOT clinical confidence scores.
// ============================================================

// ============================================================
// ESP32 / TIMING
// ============================================================

#define SERIAL_BAUD 115200

#define IMU_SDA_PIN 8
#define IMU_SCL_PIN 9
#define MPU6050_ADDR 0x68
#define IMU_INTERVAL_MS 20              // 50 Hz

#define PPG_INTERVAL_MS 10              // 100 Hz
#define PPG_SAMPLE_RATE_HZ (1000.0f / PPG_INTERVAL_MS)   // derived, not hardcoded

#define ECG_INTERVAL_MS 4               // 250 Hz
#define TEMP_INTERVAL_MS 100            // 10 Hz
#define CONTACT_INTERVAL_MS 100         // 10 Hz
#define QUALITY_INTERVAL_MS 50          // NEW: rate-limit reliability updates (20 Hz)
#define DEBUG_INTERVAL_MS 1000          // 1 Hz

// NOTE on IMPORTANT: ADC1-only pin usage is intentional and must stay
// that way. ESP32/ESP32-S3's ADC2 shares hardware with the WiFi driver
// and gives unreliable readings whenever WiFi is active. GPIO4 and
// GPIO5 (temperature, contact) are both on ADC1 -- do not move these
// to any ADC2-only pin when real hardware arrives.

// ============================================================
// IMU / MOTION
// ============================================================

#define GRAVITY_FILTER_ALPHA 0.05f
#define MOTION_FILTER_ALPHA 0.20f
#define GYRO_FILTER_ALPHA 0.20f

#define MOTION_REST_THRESHOLD 0.05f
#define MOTION_LOW_THRESHOLD 0.20f
#define MOTION_MODERATE_THRESHOLD 0.50f

#define ACC_FULL_SCALE_G 2.0f
#define GYRO_FULL_SCALE_DPS 250.0f
#define IMU_SPIKE_ACCEL_THRESHOLD 0.75f
#define IMU_SPIKE_GYRO_THRESHOLD 120.0f

// ============================================================
// PPG
// ============================================================

#define SIMULATED_HR_BPM 72.0f
#define PPG_IR_DC_LEVEL 50000.0f
#define PPG_RED_DC_LEVEL 45000.0f
#define PPG_IR_AC_AMPLITUDE 1200.0f
#define PPG_RED_AC_AMPLITUDE 720.0f
#define PPG_DC_ALPHA 0.01f
#define PPG_FILTER_ALPHA 0.20f

#define HR_MIN_BPM 40.0f
#define HR_MAX_BPM 180.0f
#define PPG_MIN_PEAK_DISTANCE_MS 300
#define PPG_PEAK_THRESHOLD 80.0f

// v1 used PPG_IBI_EXPECTED_MS (derived from SIMULATED_HR_BPM) to score
// quality. That only works because we control the ground truth here.
// A real heart's true instantaneous rate is never known in advance,
// so quality must instead come from how STABLE consecutive beats are.
#define PPG_IBI_HISTORY_LEN 5
#define PPG_IBI_STABILITY_SCALE_MS 60.0f   // tune against real data later

// ============================================================
// ECG
// ============================================================

#define ECG_SAMPLE_RATE_HZ 250.0f
#define SIMULATED_ECG_HR_BPM 72.0f
#define ECG_FILTER_ALPHA 0.25f
#define ECG_R_PEAK_THRESHOLD 0.45f
#define ECG_MIN_R_DISTANCE_MS 300

#define ECG_IBI_HISTORY_LEN 5
#define ECG_IBI_STABILITY_SCALE_MS 50.0f   // tune against real data later

// ECG is simulated as a P-QRS-T waveform.
// It is a signal-processing test source, not a patient model.

// ============================================================
// NTC TEMPERATURE
// ============================================================

#define TEMP_ADC_PIN 4                  // ADC1 -- keep off ADC2, see note above
#define TEMP_ADC_MAX 1023.0f
#define TEMP_NTC_BETA 3950.0f
#define TEMP_NTC_R0 10000.0f
#define TEMP_NTC_T0_K 298.15f

#define TEMP_FILTER_ALPHA 0.10f
#define TEMP_BASELINE_ALPHA 0.01f
#define TEMP_LOW_THRESHOLD_C 32.0f
#define TEMP_HIGH_THRESHOLD_C 35.0f
#define TEMP_VALID_MIN_C 15.0f
#define TEMP_VALID_MAX_C 45.0f

// TODO (real hardware): the Beta equation above assumes a clean,
// linear ADC response. The real ESP32 ADC has known nonlinearity,
// especially near 0V and near VREF. Before trusting this on real
// skin, calibrate against an actual reference thermometer at 2-3
// known temperatures and fit a correction curve. Do not assume the
// formula alone is accurate on physical hardware.

// Cross-check threshold: MPU6050's internal die temperature and the
// skin NTC measure very different things (chip die vs. skin surface),
// so they will never match closely -- this is a coarse plausibility
// check only (e.g. "is the NTC reading wildly implausible"), not a
// second independent skin-temperature source.
#define TEMP_CROSSCHECK_IMPLAUSIBLE_DELTA_C 25.0f

// ============================================================
// CONTACT / FSR PROXY
// ============================================================

#define CONTACT_ADC_PIN 5                // ADC1 -- keep off ADC2, see note above
#define CONTACT_ADC_MAX 1023.0f
#define CONTACT_FILTER_ALPHA 0.20f

#define CONTACT_NO_THRESHOLD 0.10f
#define CONTACT_WEAK_THRESHOLD 0.30f
#define CONTACT_GOOD_THRESHOLD 0.65f

#define CONTACT_HISTORY_LEN 5

// TODO (real hardware): a real FSR's resistance-vs-force curve is
// roughly inverse/logarithmic, not the linear sweep this potentiometer
// proxy produces. When the real FSR arrives, convert via conductance
// (1/R) before feeding it into contactFiltered, or this entire
// pipeline's contact thresholds will need to be re-tuned from scratch.

// ============================================================
// DATA STRUCTURES
// ============================================================

struct IMUData {
  float ax, ay, az;
  float gx, gy, gz;
  float temperature;                 // MPU6050 internal die temp
  float accelMagnitude;
  float angularVelocityMagnitude;
};

struct IMUQuality {
  float acceleration;
  float gyro;
  float spike;
  float range;
  float overall;
};

struct PPGData {
  float irRaw, redRaw;
  float irDC, redDC;
  float irAC, redAC;
  float filteredIR;
  float normalizedIR;
};

struct ECGData {
  float raw;
  float filtered;
};

struct TemperatureData {
  float rawC;
  float filteredC;
  float baselineC;
  float deviationC;
  float imuCrossCheckDeltaC;         // NEW: MPU6050 die temp vs skin NTC
  bool  imuCrossCheckImplausible;    // NEW: coarse plausibility flag
};

struct MultimodalQuality {
  float qPPG;
  float qECG;
  float qIMU;
  float qTEMP;
  float qCONTACT;
  float qGlobal;
};

// ============================================================
// GLOBAL STATE
// ============================================================

IMUData imu = {};
IMUQuality imuQuality = {};
PPGData ppg = {};
ECGData ecg = {};
TemperatureData skinTemp = {};
MultimodalQuality quality = {};

// IMU
float gravityX = 0.0f;
float gravityY = 0.0f;
float gravityZ = 1.0f;
float smoothedMotion = 0.0f;
float smoothedRotation = 0.0f;
float latestDynamicAcceleration = 0.0f;
float latestMotionIndex = 0.0f;
float previousAccelMagnitude = 1.0f;
float previousAngularVelocity = 0.0f;

bool imuReadOK = false;

// PPG
float irDCEstimate = PPG_IR_DC_LEVEL;
float redDCEstimate = PPG_RED_DC_LEVEL;
float filteredIR = 0.0f;
float ppgPhase = 0.0f;
float previousFilteredIR = 0.0f;
float previousPreviousFilteredIR = 0.0f;

unsigned long ppgSampleIndex = 0;
unsigned long lastPPGPeakSampleIndex = 0;
unsigned long ppgBeatCount = 0;

float ppgIBI = 0.0f;
float ppgHR = 0.0f;
float ppgLastPeakAmplitude = 0.0f;
bool haveFirstPPGPeak = false;

// NEW: short IBI history for stability-based quality (replaces
// ground-truth comparison from v1)
float ppgIBIHistory[PPG_IBI_HISTORY_LEN] = {0};
int ppgIBIHistoryCount = 0;
int ppgIBIHistoryIndex = 0;

// ECG
float ecgPhase = 0.0f;
float filteredECG = 0.0f;
float previousECG = 0.0f;
float previousPreviousECG = 0.0f;
unsigned long ecgSampleIndex = 0;
unsigned long lastRPeakSampleIndex = 0;
unsigned long ecgBeatCount = 0;
float ecgIBI = 0.0f;
float ecgHR = 0.0f;
float ecgLastRPeakAmplitude = 0.0f;
bool haveFirstRPeak = false;

// NEW: ECG IBI history for the same stability-based reasoning
float ecgIBIHistory[ECG_IBI_HISTORY_LEN] = {0};
int ecgIBIHistoryCount = 0;
int ecgIBIHistoryIndex = 0;

// Temperature
float filteredTemperature = 33.5f;
float temperatureBaseline = 33.5f;
bool tempReadOK = false;

// Contact
float contactRaw = 0.0f;
float contactFiltered = 0.0f;
const char* contactState = "NO_CONTACT";
bool ecgAvailable = false;

// NEW: contact history for stability-aware quality (decouples
// Q_CONTACT from being a bare restatement of contactFiltered)
float contactHistory[CONTACT_HISTORY_LEN] = {0};
int contactHistoryCount = 0;
int contactHistoryIndex = 0;

// Timing
unsigned long lastIMUTime = 0;
unsigned long lastPPGTime = 0;
unsigned long lastECGTime = 0;
unsigned long lastTempTime = 0;
unsigned long lastContactTime = 0;
unsigned long lastQualityTime = 0;   // NEW
unsigned long lastDebugTime = 0;

// ============================================================
// ENUMS / HELPERS
// ============================================================

enum MotionState {
  REST,
  LOW_MOTION,
  MODERATE_MOTION,
  HIGH_MOTION
};

MotionState currentMotionState = REST;

float clamp01(float x) {
  if (x < 0.0f) return 0.0f;
  if (x > 1.0f) return 1.0f;
  return x;
}

float clampf(float x, float low, float high) {
  if (x < low) return low;
  if (x > high) return high;
  return x;
}

float maxAbs3(float a, float b, float c) {
  return fmaxf(fabsf(a), fmaxf(fabsf(b), fabsf(c)));
}

const char* motionStateToString(MotionState state) {
  switch (state) {
    case REST: return "REST";
    case LOW_MOTION: return "LOW_MOTION";
    case MODERATE_MOTION: return "MODERATE_MOTION";
    case HIGH_MOTION: return "HIGH_MOTION";
  }
  return "UNKNOWN";
}

const char* temperatureStateToString(float tempC) {
  if (tempC < TEMP_LOW_THRESHOLD_C) return "LOW";
  if (tempC > TEMP_HIGH_THRESHOLD_C) return "HIGH";
  return "NORMAL";
}

// NEW: generic helper -- push a value into a small ring history and
// return the coefficient-of-variation-like stability score in [0,1].
// Used by PPG, ECG (interval stability) and contact (level stability).
float pushHistoryAndGetStability(float* history, int len, int& count,
                                  int& index, float newValue,
                                  float scale) {
  history[index] = newValue;
  index = (index + 1) % len;
  if (count < len) count++;

  if (count < 2) {
    return 0.0f;  // not enough history yet to judge stability
  }

  float mean = 0.0f;
  for (int i = 0; i < count; i++) mean += history[i];
  mean /= count;

  float variance = 0.0f;
  for (int i = 0; i < count; i++) {
    float d = history[i] - mean;
    variance += d * d;
  }
  variance /= count;

  float stdDev = sqrtf(variance);
  return clamp01(1.0f - (stdDev / scale));
}

// ============================================================
// IMU
// ============================================================

void initializeMPU6050() {
  Wire.begin(IMU_SDA_PIN, IMU_SCL_PIN);

  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x6B);              // PWR_MGMT_1
  Wire.write(0x00);              // wake up
  Wire.endTransmission();

  delay(100);
  Serial.println("MPU6050 initialized.");
}

bool readMPU6050() {
  Wire.beginTransmission(MPU6050_ADDR);
  Wire.write(0x3B);

  if (Wire.endTransmission(false) != 0) {
    return false;
  }

  const uint8_t count = 14;
  if (Wire.requestFrom(MPU6050_ADDR, count) != count) {
    return false;
  }

  int16_t rawAx = (Wire.read() << 8) | Wire.read();
  int16_t rawAy = (Wire.read() << 8) | Wire.read();
  int16_t rawAz = (Wire.read() << 8) | Wire.read();
  int16_t rawTemp = (Wire.read() << 8) | Wire.read();
  int16_t rawGx = (Wire.read() << 8) | Wire.read();
  int16_t rawGy = (Wire.read() << 8) | Wire.read();
  int16_t rawGz = (Wire.read() << 8) | Wire.read();

  imu.ax = rawAx / 16384.0f;
  imu.ay = rawAy / 16384.0f;
  imu.az = rawAz / 16384.0f;

  imu.gx = rawGx / 131.0f;
  imu.gy = rawGy / 131.0f;
  imu.gz = rawGz / 131.0f;

  imu.temperature = rawTemp / 340.0f + 36.53f;   // MPU6050 die temp

  imu.accelMagnitude =
      sqrtf(imu.ax * imu.ax +
            imu.ay * imu.ay +
            imu.az * imu.az);

  imu.angularVelocityMagnitude =
      sqrtf(imu.gx * imu.gx +
            imu.gy * imu.gy +
            imu.gz * imu.gz);

  return true;
}

void updateGravityEstimate() {
  gravityX = GRAVITY_FILTER_ALPHA * imu.ax +
             (1.0f - GRAVITY_FILTER_ALPHA) * gravityX;
  gravityY = GRAVITY_FILTER_ALPHA * imu.ay +
             (1.0f - GRAVITY_FILTER_ALPHA) * gravityY;
  gravityZ = GRAVITY_FILTER_ALPHA * imu.az +
             (1.0f - GRAVITY_FILTER_ALPHA) * gravityZ;
}

float calculateDynamicAcceleration() {
  float dx = imu.ax - gravityX;
  float dy = imu.ay - gravityY;
  float dz = imu.az - gravityZ;

  return sqrtf(dx * dx + dy * dy + dz * dz);
}

float calculateMotionIndex(float dynamicAcceleration) {
  smoothedMotion =
      MOTION_FILTER_ALPHA * dynamicAcceleration +
      (1.0f - MOTION_FILTER_ALPHA) * smoothedMotion;

  smoothedRotation =
      GYRO_FILTER_ALPHA * imu.angularVelocityMagnitude +
      (1.0f - GYRO_FILTER_ALPHA) * smoothedRotation;

  float translationScore = clamp01(smoothedMotion / 2.0f);
  float rotationScore = clamp01(smoothedRotation / 180.0f);

  return clamp01(0.5f * translationScore +
                 0.5f * rotationScore);
}

void updateIMUQuality() {
  // In YAG-VI, motion is contextual information, not inherently
  // a broken IMU. Q_IMU therefore focuses on sensor plausibility,
  // range and abrupt sample discontinuity.

  float qAcc =
      (fabsf(imu.ax) <= ACC_FULL_SCALE_G &&
       fabsf(imu.ay) <= ACC_FULL_SCALE_G &&
       fabsf(imu.az) <= ACC_FULL_SCALE_G) ? 1.0f : 0.0f;

  float qGyro =
      (fabsf(imu.gx) <= GYRO_FULL_SCALE_DPS &&
       fabsf(imu.gy) <= GYRO_FULL_SCALE_DPS &&
       fabsf(imu.gz) <= GYRO_FULL_SCALE_DPS) ? 1.0f : 0.0f;

  float accelChange =
      fabsf(imu.accelMagnitude - previousAccelMagnitude);
  float gyroChange =
      fabsf(imu.angularVelocityMagnitude - previousAngularVelocity);

  float accelPenalty =
      clamp01(accelChange / IMU_SPIKE_ACCEL_THRESHOLD);
  float gyroPenalty =
      clamp01(gyroChange / IMU_SPIKE_GYRO_THRESHOLD);

  float qSpike =
      clamp01(1.0f - 0.5f * accelPenalty - 0.5f * gyroPenalty);

  float qRange = fminf(qAcc, qGyro);

  imuQuality.acceleration = qAcc;
  imuQuality.gyro = qGyro;
  imuQuality.spike = qSpike;
  imuQuality.range = qRange;
  imuQuality.overall =
      clamp01(0.35f * qAcc +
              0.35f * qGyro +
              0.30f * qSpike);

  previousAccelMagnitude = imu.accelMagnitude;
  previousAngularVelocity = imu.angularVelocityMagnitude;
}

// ============================================================
// SYNTHETIC PPG
// ============================================================

void generateSyntheticPPG() {
  const float frequency = SIMULATED_HR_BPM / 60.0f;
  // FIXED: was a bare "100.0f" -- now derived from the named
  // sample-rate constant so changing PPG_INTERVAL_MS can't silently
  // desynchronize this phase increment from the rest of the code.
  const float phaseIncrement =
      2.0f * PI * frequency / PPG_SAMPLE_RATE_HZ;

  ppgPhase += phaseIncrement;
  if (ppgPhase >= 2.0f * PI) {
    ppgPhase -= 2.0f * PI;
  }

  float pulse = sinf(ppgPhase) +
                0.25f * sinf(2.0f * ppgPhase);

  float noise =
      40.0f * sinf(17.0f * ppgPhase);

  ppg.irRaw = PPG_IR_DC_LEVEL +
              PPG_IR_AC_AMPLITUDE * pulse +
              noise;

  ppg.redRaw = PPG_RED_DC_LEVEL +
               PPG_RED_AC_AMPLITUDE * pulse +
               0.5f * noise;
}

void processPPGSignal() {
  generateSyntheticPPG();

  irDCEstimate =
      PPG_DC_ALPHA * ppg.irRaw +
      (1.0f - PPG_DC_ALPHA) * irDCEstimate;

  redDCEstimate =
      PPG_DC_ALPHA * ppg.redRaw +
      (1.0f - PPG_DC_ALPHA) * redDCEstimate;

  ppg.irDC = irDCEstimate;
  ppg.redDC = redDCEstimate;

  ppg.irAC = ppg.irRaw - ppg.irDC;
  ppg.redAC = ppg.redRaw - ppg.redDC;

  filteredIR =
      PPG_FILTER_ALPHA * ppg.irAC +
      (1.0f - PPG_FILTER_ALPHA) * filteredIR;

  ppg.filteredIR = filteredIR;

  ppg.normalizedIR =
      (fabsf(ppg.irDC) > 1.0f) ?
      (ppg.irAC / ppg.irDC) : 0.0f;

  // Peak detector uses the sample index of the synthetic stream.
  bool localMaximum =
      previousFilteredIR > previousPreviousFilteredIR &&
      previousFilteredIR >= ppg.filteredIR;

  bool aboveThreshold =
      fabsf(previousFilteredIR) > PPG_PEAK_THRESHOLD;

  unsigned long minPeakSamples =
      (unsigned long)((PPG_MIN_PEAK_DISTANCE_MS * PPG_SAMPLE_RATE_HZ) / 1000.0f);

  bool enoughDistance =
      !haveFirstPPGPeak ||
      (ppgSampleIndex - lastPPGPeakSampleIndex >=
       minPeakSamples);

  if (localMaximum && aboveThreshold && enoughDistance) {
    if (!haveFirstPPGPeak) {
      haveFirstPPGPeak = true;
      lastPPGPeakSampleIndex = ppgSampleIndex;
      ppgLastPeakAmplitude = fabsf(previousFilteredIR);
      ppgBeatCount = 1;
    } else {
      unsigned long deltaSamples =
          ppgSampleIndex - lastPPGPeakSampleIndex;

      ppgIBI =
          (1000.0f * (float)deltaSamples) / PPG_SAMPLE_RATE_HZ;

      float candidateHR =
          60000.0f / ppgIBI;

      if (candidateHR >= HR_MIN_BPM &&
          candidateHR <= HR_MAX_BPM) {
        ppgHR = candidateHR;
        ppgLastPeakAmplitude = fabsf(previousFilteredIR);
        ppgBeatCount++;

        // NEW: feed this real (non-ground-truth) interval into the
        // stability history used for quality scoring.
        pushHistoryAndGetStability(ppgIBIHistory, PPG_IBI_HISTORY_LEN,
                                    ppgIBIHistoryCount, ppgIBIHistoryIndex,
                                    ppgIBI, PPG_IBI_STABILITY_SCALE_MS);
      }

      lastPPGPeakSampleIndex = ppgSampleIndex;
    }
  }

  previousPreviousFilteredIR = previousFilteredIR;
  previousFilteredIR = ppg.filteredIR;
}

// ============================================================
// SYNTHETIC ECG
// ============================================================

float gaussianPulse(float phase, float center, float width, float amplitude) {
  float d = phase - center;
  return amplitude * expf(-(d * d) / (2.0f * width * width));
}

void generateSyntheticECG() {
  const float frequency = SIMULATED_ECG_HR_BPM / 60.0f;
  const float phaseIncrement = frequency / ECG_SAMPLE_RATE_HZ;

  ecgPhase += phaseIncrement;
  if (ecgPhase >= 1.0f) {
    ecgPhase -= 1.0f;
  }

  float baseline = 0.01f * sinf(2.0f * PI * ecgPhase);

  float p = gaussianPulse(ecgPhase, 0.18f, 0.035f, 0.12f);
  float q = gaussianPulse(ecgPhase, 0.285f, 0.012f, -0.18f);
  float r = gaussianPulse(ecgPhase, 0.300f, 0.008f, 1.20f);
  float s = gaussianPulse(ecgPhase, 0.318f, 0.012f, -0.30f);
  float t = gaussianPulse(ecgPhase, 0.54f, 0.060f, 0.32f);

  ecg.raw = baseline + p + q + r + s + t;

  filteredECG =
      ECG_FILTER_ALPHA * ecg.raw +
      (1.0f - ECG_FILTER_ALPHA) * filteredECG;

  ecg.filtered = filteredECG;
}

void processECGSignal() {
  generateSyntheticECG();

  // ECG availability is coupled to the touch/contact proxy.
  // This is the availability mask M_ECG(t), kept explicitly separate
  // from the reliability score Q_ECG(t) computed below.
  ecgAvailable = contactFiltered >= CONTACT_GOOD_THRESHOLD;

  if (!ecgAvailable) {
    ecgHR = 0.0f;
    return;
  }

  bool localMaximum =
      previousECG > previousPreviousECG &&
      previousECG >= ecg.filtered;

  bool aboveThreshold =
      previousECG > ECG_R_PEAK_THRESHOLD;

  unsigned long minRSamples =
      (unsigned long)((ECG_MIN_R_DISTANCE_MS * ECG_SAMPLE_RATE_HZ) / 1000.0f);

  bool enoughDistance =
      !haveFirstRPeak ||
      (ecgSampleIndex - lastRPeakSampleIndex >= minRSamples);

  if (localMaximum && aboveThreshold && enoughDistance) {
    if (!haveFirstRPeak) {
      haveFirstRPeak = true;
      lastRPeakSampleIndex = ecgSampleIndex;
      ecgLastRPeakAmplitude = fabsf(previousECG);
      ecgBeatCount = 1;
    } else {
      unsigned long deltaSamples =
          ecgSampleIndex - lastRPeakSampleIndex;

      ecgIBI =
          (1000.0f * (float)deltaSamples) / ECG_SAMPLE_RATE_HZ;

      float candidateHR =
          60000.0f / ecgIBI;

      if (candidateHR >= HR_MIN_BPM &&
          candidateHR <= HR_MAX_BPM) {
        ecgHR = candidateHR;
        ecgLastRPeakAmplitude = fabsf(previousECG);
        ecgBeatCount++;

        // NEW: same stability-history approach as PPG.
        pushHistoryAndGetStability(ecgIBIHistory, ECG_IBI_HISTORY_LEN,
                                    ecgIBIHistoryCount, ecgIBIHistoryIndex,
                                    ecgIBI, ECG_IBI_STABILITY_SCALE_MS);
      }

      lastRPeakSampleIndex = ecgSampleIndex;
    }
  }

  previousPreviousECG = previousECG;
  previousECG = ecg.filtered;
}

// ============================================================
// REAL WOKWI NTC -> TEMPERATURE
// ============================================================

void readSkinTemperature() {
  int adc = analogRead(TEMP_ADC_PIN);
  tempReadOK = (adc > 0 && adc < 1023);

  adc = (int)clampf((float)adc, 1.0f, 1022.0f);

  // Wokwi NTC module: 10K NTC + 10K divider.
  // TODO (real hardware): see calibration note near TEMP_NTC_BETA above.
  float resistance =
      TEMP_NTC_R0 /
      (TEMP_ADC_MAX / (float)adc - 1.0f);

  if (resistance <= 0.0f || !isfinite(resistance)) {
    tempReadOK = false;
    return;
  }

  float temperatureK =
      1.0f /
      ((1.0f / TEMP_NTC_T0_K) +
       (logf(resistance / TEMP_NTC_R0) / TEMP_NTC_BETA));

  skinTemp.rawC = temperatureK - 273.15f;

  if (!isfinite(skinTemp.rawC) ||
      skinTemp.rawC < TEMP_VALID_MIN_C ||
      skinTemp.rawC > TEMP_VALID_MAX_C) {
    tempReadOK = false;
    return;
  }

  tempReadOK = true;
}

void processTemperature() {
  readSkinTemperature();

  if (!tempReadOK) {
    return;
  }

  filteredTemperature =
      TEMP_FILTER_ALPHA * skinTemp.rawC +
      (1.0f - TEMP_FILTER_ALPHA) * filteredTemperature;

  temperatureBaseline =
      TEMP_BASELINE_ALPHA * filteredTemperature +
      (1.0f - TEMP_BASELINE_ALPHA) * temperatureBaseline;

  skinTemp.filteredC = filteredTemperature;
  skinTemp.baselineC = temperatureBaseline;
  skinTemp.deviationC =
      skinTemp.filteredC - skinTemp.baselineC;

  // NEW: coarse plausibility cross-check using MPU6050's internal die
  // temperature, which was already being read and previously discarded.
  // This is NOT a second skin-temperature source -- die temp and skin
  // temp measure fundamentally different things -- it only catches
  // grossly implausible NTC readings (e.g. a disconnected sensor
  // reading as a wildly different value than the whole board's
  // ambient temperature).
  if (imuReadOK) {
    skinTemp.imuCrossCheckDeltaC = imu.temperature - skinTemp.filteredC;
    skinTemp.imuCrossCheckImplausible =
        fabsf(skinTemp.imuCrossCheckDeltaC) > TEMP_CROSSCHECK_IMPLAUSIBLE_DELTA_C;
  }
}

// ============================================================
// CONTACT / FSR PROXY
// ============================================================

void processContact() {
  int adc = analogRead(CONTACT_ADC_PIN);

  contactRaw =
      clamp01((float)adc / CONTACT_ADC_MAX);

  contactFiltered =
      CONTACT_FILTER_ALPHA * contactRaw +
      (1.0f - CONTACT_FILTER_ALPHA) * contactFiltered;

  if (contactFiltered < CONTACT_NO_THRESHOLD) {
    contactState = "NO_CONTACT";
  } else if (contactFiltered < CONTACT_WEAK_THRESHOLD) {
    contactState = "WEAK_CONTACT";
  } else if (contactFiltered < CONTACT_GOOD_THRESHOLD) {
    contactState = "CONTACT";
  } else {
    contactState = "GOOD_CONTACT";
  }
}

// ============================================================
// RELIABILITY / Q(t) SIMULATION SURROGATE
// ============================================================

float calculatePPGQuality() {
  // Waveform amplitude quality.
  float amplitudeQuality =
      clamp01(ppgLastPeakAmplitude / 800.0f);

  // FIXED: no longer compares against a fixed ground-truth IBI
  // (PPG_IBI_EXPECTED_MS). A real device never knows the true
  // instantaneous HR in advance. Instead this measures how STABLE
  // consecutive detected beats are -- consistent with what any real
  // PPG quality estimator would actually have access to.
  float stabilityQuality = 0.0f;
  if (ppgIBIHistoryCount >= 2) {
    float mean = 0.0f;
    for (int i = 0; i < ppgIBIHistoryCount; i++) mean += ppgIBIHistory[i];
    mean /= ppgIBIHistoryCount;

    float variance = 0.0f;
    for (int i = 0; i < ppgIBIHistoryCount; i++) {
      float d = ppgIBIHistory[i] - mean;
      variance += d * d;
    }
    variance /= ppgIBIHistoryCount;

    float stdDev = sqrtf(variance);
    stabilityQuality = clamp01(1.0f - stdDev / PPG_IBI_STABILITY_SCALE_MS);
  }

  // Contact and motion are contextual reliability factors.
  float motionFactor =
      clamp01(1.0f - 0.70f * latestMotionIndex);

  float contactFactor = contactFiltered;

  float q =
      0.35f * amplitudeQuality +
      0.25f * stabilityQuality +
      0.20f * motionFactor +
      0.20f * contactFactor;

  return clamp01(q);
}

float calculateECGQuality() {
  if (!ecgAvailable) {
    return 0.0f;
  }

  float amplitudeQuality =
      clamp01(ecgLastRPeakAmplitude / 0.8f);

  // FIXED: replaced binary "is HR in valid range" (which barely
  // discriminates anything) with the same beat-stability reasoning
  // used for PPG.
  float stabilityQuality = 0.0f;
  if (ecgIBIHistoryCount >= 2) {
    float mean = 0.0f;
    for (int i = 0; i < ecgIBIHistoryCount; i++) mean += ecgIBIHistory[i];
    mean /= ecgIBIHistoryCount;

    float variance = 0.0f;
    for (int i = 0; i < ecgIBIHistoryCount; i++) {
      float d = ecgIBIHistory[i] - mean;
      variance += d * d;
    }
    variance /= ecgIBIHistoryCount;

    float stdDev = sqrtf(variance);
    stabilityQuality = clamp01(1.0f - stdDev / ECG_IBI_STABILITY_SCALE_MS);
  }

  return clamp01(0.5f * amplitudeQuality +
                 0.5f * stabilityQuality);
}

float calculateTemperatureQuality() {
  if (!tempReadOK) return 0.0f;

  float rangeQuality =
      (skinTemp.filteredC >= TEMP_VALID_MIN_C &&
       skinTemp.filteredC <= TEMP_VALID_MAX_C) ? 1.0f : 0.0f;

  // NEW: fold in the IMU cross-check plausibility flag.
  float crossCheckQuality = skinTemp.imuCrossCheckImplausible ? 0.5f : 1.0f;

  return clamp01(0.7f * rangeQuality + 0.3f * crossCheckQuality);
}

float calculateContactQuality() {
  // FIXED (deliberate design decision, not an accident): v1 set
  // Q_CONTACT = contactFiltered directly, which made "how available
  // is contact" and "how good is contact" the same number. That may
  // be defensible, but it should be a decision, not a default.
  //
  // Here, Q_CONTACT instead reflects contact-level STABILITY over
  // recent samples, combined with the level itself. This means a
  // contact reading that is high but jittery (e.g. the watch is
  // loose and repeatedly making/breaking good contact) scores lower
  // than one that is high and steady -- which is the more physically
  // meaningful notion of "reliable contact."
  float levelFactor = contactFiltered;

  float stabilityFactor =
      pushHistoryAndGetStability(contactHistory, CONTACT_HISTORY_LEN,
                                  contactHistoryCount, contactHistoryIndex,
                                  contactFiltered, 0.15f);

  return clamp01(0.6f * levelFactor + 0.4f * stabilityFactor);
}

void updateMultimodalQuality() {
  quality.qPPG = calculatePPGQuality();
  quality.qECG = calculateECGQuality();
  quality.qIMU = imuReadOK ? imuQuality.overall : 0.0f;
  quality.qTEMP = calculateTemperatureQuality();
  quality.qCONTACT = calculateContactQuality();   // now decoupled, see above

  // Availability-aware weighted global reliability surrogate.
  // Missing modalities do not automatically become zero-quality
  // observations. The learned Q(t) model will replace this
  // deterministic surrogate during the PyTorch research phase.
  float weightedSum = 0.0f;
  float activeWeight = 0.0f;

  // PPG is continuously available in this simulation.
  weightedSum += 0.30f * quality.qPPG;
  activeWeight += 0.30f;

  // ECG is intermittent and is available only when the contact
  // proxy represents a sufficiently good touch/skin interface.
  if (ecgAvailable) {
    weightedSum += 0.20f * quality.qECG;
    activeWeight += 0.20f;
  }

  if (imuReadOK) {
    weightedSum += 0.15f * quality.qIMU;
    activeWeight += 0.15f;
  }

  if (tempReadOK) {
    weightedSum += 0.10f * quality.qTEMP;
    activeWeight += 0.10f;
  }

  bool contactAvailable =
      contactFiltered > CONTACT_NO_THRESHOLD;

  if (contactAvailable) {
    weightedSum += 0.25f * quality.qCONTACT;
    activeWeight += 0.25f;
  }

  quality.qGlobal =
      (activeWeight > 0.0f)
          ? clamp01(weightedSum / activeWeight)
          : 0.0f;
}

// ============================================================
// RELIABILITY-WEIGHTED HEART-RATE FUSION
// ============================================================

float fusedHR() {
  float weighted = 0.0f;
  float weight = 0.0f;

  if (ppgHR >= HR_MIN_BPM && ppgHR <= HR_MAX_BPM) {
    weighted += quality.qPPG * ppgHR;
    weight += quality.qPPG;
  }

  if (ecgAvailable &&
      ecgHR >= HR_MIN_BPM &&
      ecgHR <= HR_MAX_BPM) {
    weighted += quality.qECG * ecgHR;
    weight += quality.qECG;
  }

  if (weight <= 0.0001f) return 0.0f;
  return weighted / weight;
}

// ============================================================
// MULTIMODAL FRAME
// ============================================================

void printMultimodalFrame() {
  Serial.println();
  Serial.println("========= YAG-VI MULTIMODAL FRAME (v2) =========");

  Serial.printf(
      "Availability  : PPG=%d ECG=%d IMU=%d TEMP=%d CONTACT=%d\n",
      1,
      ecgAvailable ? 1 : 0,
      imuReadOK ? 1 : 0,
      tempReadOK ? 1 : 0,
      contactFiltered > CONTACT_NO_THRESHOLD ? 1 : 0);

  Serial.printf("HR_PPG        : %.1f BPM\n", ppgHR);
  Serial.printf("HR_ECG        : %.1f BPM\n", ecgAvailable ? ecgHR : 0.0f);
  Serial.printf("HR_FUSED      : %.1f BPM\n", fusedHR());
  Serial.printf("Skin Temp     : %.2f C\n", skinTemp.filteredC);
  Serial.printf("IMU Die Temp  : %.2f C  (cross-check delta %.2f, implausible=%d)\n",
                imu.temperature, skinTemp.imuCrossCheckDeltaC,
                skinTemp.imuCrossCheckImplausible ? 1 : 0);
  Serial.printf("Contact       : %.3f (%s)\n",
                contactFiltered,
                contactState);
  Serial.printf("Motion Index  : %.3f (%s)\n",
                latestMotionIndex,
                motionStateToString(currentMotionState));

  Serial.println();
  Serial.println("----- RELIABILITY SURROGATES -----");
  Serial.printf("Q_PPG         : %.3f\n", quality.qPPG);
  Serial.printf("Q_ECG         : %.3f\n", quality.qECG);
  Serial.printf("Q_IMU         : %.3f\n", quality.qIMU);
  Serial.printf("Q_TEMP        : %.3f\n", quality.qTEMP);
  Serial.printf("Q_CONTACT     : %.3f\n", quality.qCONTACT);
  Serial.printf("Q_GLOBAL      : %.3f\n", quality.qGlobal);

  Serial.println();
  Serial.println("----- SIGNAL EVIDENCE -----");
  Serial.printf("PPG IBI       : %.1f ms\n", ppgIBI);
  Serial.printf("ECG IBI       : %.1f ms\n", ecgAvailable ? ecgIBI : 0.0f);
  Serial.printf("PPG Beats     : %lu\n", ppgBeatCount);
  Serial.printf("ECG Beats     : %lu\n", ecgBeatCount);
  Serial.printf("Temp Delta    : %+.2f C\n", skinTemp.deviationC);

  Serial.println();
  Serial.println("----- NOTE -----");
  Serial.println("Q values are deterministic simulation surrogates.");
  Serial.println("PPG/ECG quality now uses beat-to-beat STABILITY, not");
  Serial.println("ground-truth comparison -- this matches what a real");
  Serial.println("device can actually measure.");
  Serial.println("Learned Q(t) belongs to the PC/PyTorch research model.");
  Serial.println("Glucose estimation is not generated in firmware.");
  Serial.println("==================================================");

  // Compact machine-readable line for a future phone/PC backend.
  Serial.printf(
      "FRAME,%lu,%.2f,%.2f,%.2f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f\n",
      millis(),
      ppgHR,
      ecgAvailable ? ecgHR : 0.0f,
      skinTemp.filteredC,
      contactFiltered,
      latestMotionIndex,
      quality.qPPG,
      quality.qECG,
      quality.qIMU,
      quality.qTEMP,
      quality.qCONTACT,
      quality.qGlobal);
}

// ============================================================
// SETUP
// ============================================================

void setup() {
  Serial.begin(SERIAL_BAUD);
  analogReadResolution(10);

  pinMode(TEMP_ADC_PIN, INPUT);
  pinMode(CONTACT_ADC_PIN, INPUT);

  delay(1000);

  Serial.println();
  Serial.println("================================================");
  Serial.println("      YAG-VI FINAL WOKWI SIMULATION NODE (v2)   ");
  Serial.println("================================================");
  Serial.println("IMU  : Wokwi MPU6050 @ 50 Hz");
  Serial.println("PPG  : Synthetic MAX30102-like source @ 100 Hz");
  Serial.println("ECG  : Synthetic single-lead waveform @ 250 Hz");
  Serial.println("TEMP : Wokwi NTC thermistor on GPIO 4 @ 10 Hz (ADC1)");
  Serial.println("FSR  : Potentiometer contact proxy on GPIO 5 @ 10 Hz (ADC1)");
  Serial.println();
  Serial.println("Research-facing pipeline:");
  Serial.println("acquisition -> preprocessing -> evidence -> reliability");
  Serial.println("-> reliability-weighted multimodal state");
  Serial.println();
  Serial.println("v2 changes: stability-based PPG/ECG quality (no ground-");
  Serial.println("truth comparison), decoupled Q_CONTACT, rate-limited");
  Serial.println("reliability updates, IMU-temp cross-check.");
  Serial.println();
  Serial.println("PPG ground-truth generator HR: 72.0 BPM");
  Serial.println("ECG ground-truth generator HR: 72.0 BPM");
  Serial.println("Glucose task: intentionally not fabricated in firmware");
  Serial.println("================================================");

  initializeMPU6050();

  unsigned long now = millis();
  lastIMUTime = now;
  lastPPGTime = now;
  lastECGTime = now;
  lastTempTime = now;
  lastContactTime = now;
  lastQualityTime = now;
  lastDebugTime = now;
}

// ============================================================
// MAIN LOOP
// ============================================================

void loop() {
  unsigned long now = millis();

  // ----------------------------------------------------------
  // Contact first: ECG availability and PPG quality depend on it.
  // ----------------------------------------------------------
  if (now - lastContactTime >= CONTACT_INTERVAL_MS) {
    lastContactTime = now;
    processContact();
  }

  // ----------------------------------------------------------
  // PPG — 100 Hz
  // ----------------------------------------------------------
  if (now - lastPPGTime >= PPG_INTERVAL_MS) {
    lastPPGTime = now;
    processPPGSignal();
    ppgSampleIndex++;
  }

  // ----------------------------------------------------------
  // ECG — 250 Hz
  // ----------------------------------------------------------
  if (now - lastECGTime >= ECG_INTERVAL_MS) {
    lastECGTime = now;
    processECGSignal();
    ecgSampleIndex++;
  }

  // ----------------------------------------------------------
  // IMU — 50 Hz
  // ----------------------------------------------------------
  if (now - lastIMUTime >= IMU_INTERVAL_MS) {
    lastIMUTime = now;

    imuReadOK = readMPU6050();

    if (imuReadOK) {
      updateGravityEstimate();
      latestDynamicAcceleration = calculateDynamicAcceleration();
      latestMotionIndex = calculateMotionIndex(latestDynamicAcceleration);

      if (latestMotionIndex < MOTION_REST_THRESHOLD) {
        currentMotionState = REST;
      } else if (latestMotionIndex < MOTION_LOW_THRESHOLD) {
        currentMotionState = LOW_MOTION;
      } else if (latestMotionIndex < MOTION_MODERATE_THRESHOLD) {
        currentMotionState = MODERATE_MOTION;
      } else {
        currentMotionState = HIGH_MOTION;
      }

      updateIMUQuality();
    }
  }

  // ----------------------------------------------------------
  // Temperature — 10 Hz
  // ----------------------------------------------------------
  if (now - lastTempTime >= TEMP_INTERVAL_MS) {
    lastTempTime = now;
    processTemperature();
  }

  // ----------------------------------------------------------
  // Reliability update — NOW RATE-LIMITED (was unthrottled in v1)
  // ----------------------------------------------------------
  if (now - lastQualityTime >= QUALITY_INTERVAL_MS) {
    lastQualityTime = now;
    updateMultimodalQuality();
  }

  // ----------------------------------------------------------
  // Debug — 1 Hz
  // ----------------------------------------------------------
  if (now - lastDebugTime >= DEBUG_INTERVAL_MS) {
    lastDebugTime = now;
    printMultimodalFrame();
  }
}