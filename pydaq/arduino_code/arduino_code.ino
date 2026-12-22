/*
 * PyDAQ Firmware PYDAQ4 (PYDAQ3 compatible) (also supports PYDAQ2.1) — High-Speed Hardware-Timed Binary Protocol
 * Author: Samir Angelo Milani Martins
 * - https://www.samirmartins.com.br
 * - https://www.github.com/samirmartins/
 *
 * Features:
 * - 500000 baud (0.0% UART clock error at 16 MHz on ATmega328P)
 * - ADC prescaler 64 on AVR (~56 us per analogRead, 2x faster)
 * - Drift-free micros() accumulator timing (preserves all 6 PWM pins D3/5/6/9/10/11)
 * - Zero dynamic String allocations (fixed char buffer)
 * - UART pin protection (D0/D1 never touched; D2 to the last pin of the board, values 0..255)
 *
 * Commands (PC -> Arduino, terminated by '\n'):
 *   V                        -> Handshake: replies "PYDAQ2.1\n"
 *   T:<session>              -> Measured time: replies "PYDAQ3,<session>,<board>,<analog inputs>,<digital pins>"
 *   A:<input>,...            -> Read these analog inputs (0 = A0) into channels 0, 1, ... (default A0..A5)
 *   S:<period_us>,<ai_mask>  -> Start hardware-timed binary streaming
 *   W:<pin>:<val>,...        -> Update digital/PWM outputs (D2 to the last pin of the board)
 *   <pin>:<val>,...          -> Legacy alias for W:
 *   Q:<sample>,<pin>:<val>,... -> Same, but only right after the given sample of the stream is read
 *   P:<ai_mask>[|<pin>:<val>,...] -> Actuate (optional) and return 1 binary frame
 *   0                        -> Stop streaming, set D2..D13 and every other pin used LOW
 *
 * Binary Frame (Arduino -> PC):
 *   [0xAA][0x55][ai_mask][seq_lo][seq_hi][adc0_lo][adc0_hi]...[xor_checksum]
 *   Bit 6 of ai_mask is set once a Q: change was applied late or did not fit in the queue
 */

#include <Arduino.h>
#include <util/crc16.h>

static uint32_t session, eventIndex, eventTick;
static uint8_t flags;
static bool timed;

static void append(uint8_t *frame, uint8_t &pos, uint32_t value, uint8_t bytes = 4) {
  memcpy(frame + pos, &value, bytes);
  pos += bytes;
}

// Analog input read into each channel of the frame, set by A:
static uint8_t analogInputs[6] = {0, 1, 2, 3, 4, 5};
// Pins above D13 that were driven, to set them LOW again on stop
static uint8_t usedPins[(NUM_DIGITAL_PINS + 7) / 8];
static const uint8_t CMD_BUF_SIZE = 128; // fits a command with 12 output pins

static char cmdBuf[CMD_BUF_SIZE];
static uint8_t cmdLen = 0;

static bool streaming = false;
static uint8_t streamMask = 0;
static uint32_t periodUs = 1000;
static uint32_t nextTick = 0;
static uint32_t seq = 0;

// Output changes waiting for their sample, in order
struct OutputChange {
  uint16_t sample;
  uint8_t pin;
  uint8_t val;
};
static const uint8_t OUTPUT_QUEUE_SIZE = 128;
static const uint8_t LATE_FLAG = 0x40;
#if defined(ARDUINO_AVR_MEGA2560) || defined(ARDUINO_AVR_MEGA)
static const uint8_t RING_SIZE = 16, BLOCK_WORDS = 96;
#else
static const uint8_t RING_SIZE = 4, BLOCK_WORDS = 80;
#endif
struct __attribute__((packed)) ScanBlock {
  uint16_t magic;
  uint32_t nonce, first, tick;
  uint16_t period;
  uint8_t mask, count, error, depth;
  uint16_t data[BLOCK_WORDS], crc;
};
static union {
  OutputChange changes[OUTPUT_QUEUE_SIZE];
  uint16_t digital[64];
  struct {
    volatile uint16_t masks[256];
    volatile uint32_t ticks[64];
  } output;
  volatile ScanBlock blocks[RING_SIZE];
} storage;
static uint8_t queueHead = 0;
static uint8_t queueCount = 0;
static bool outputLate = false;

// S1 packets: ! opcode session(8) cycle(8) payload crc16(4), all fields hexadecimal.
// The queue is exclusive with Q streaming. Use the same storage for 64 digital scans.
static char mode;
static bool running, pending;
static uint32_t total;
static uint16_t outputMask;
static uint8_t duties[14];

static uint32_t baud = 500000, linkStarted;
static bool awaitingEcho;

static void setLink(uint32_t speed) {
  if (speed == baud) return;
#if defined(__AVR__) && !defined(USBCON)
  Serial.flush();
#endif
  baud = speed;
  Serial.begin(baud);
  cmdLen = 0;
  awaitingEcho = speed != 500000;
  linkStarted = micros();
}

#ifndef __AVR__
extern "C" uint32_t linkSpeed() { return baud; }
#endif
static void haltADC();
static void haltOutput();
static void writeDigitalMask(uint16_t bits);
static volatile uint8_t outputStatus;
static void stopAndZeroOutputs() {
  haltOutput();
  haltADC();
#if defined(__AVR__)
  ADCSRA = (ADCSRA & ~7) | 6;
#endif
  mode = 0;
  pending = running = false;
  streaming = timed = false;
  flags = 0;
  queueCount = 0;
  outputLate = false;
  // Stop command: Turn off usable actuator pins (D2 to D13), preserving UART RX/TX (D0/D1)
  for (int i = 2; i <= 13; i++) {
    pinMode(i, OUTPUT);
    digitalWrite(i, LOW);
  }
  for (int i = 14; i < NUM_DIGITAL_PINS; i++) {
    if (usedPins[i / 8] & (1 << (i % 8))) {
      digitalWrite(i, LOW);
    }
  }
  memset(usedPins, 0, sizeof(usedPins));
  for (uint8_t ch = 0; ch < 6; ch++) {
    analogInputs[ch] = ch;
  }
}

static void setOutput(uint8_t pin, uint8_t val) {
  pinMode(pin, OUTPUT);
  analogWrite(pin, val);
  usedPins[pin / 8] |= 1 << (pin % 8);
}

static void queueOutput(uint16_t sample, uint8_t pin, uint8_t val) {
  if (queueCount == OUTPUT_QUEUE_SIZE) {
    flags |= 2;
    outputLate = true;
    return;
  }
  OutputChange &change = storage.changes[(uint8_t)(queueHead + queueCount) % OUTPUT_QUEUE_SIZE];
  change.sample = sample;
  change.pin = pin;
  change.val = val;
  queueCount++;
}

static void applyDueOutputs() {
  while (queueCount > 0) {
    const OutputChange &change = storage.changes[queueHead];
    int16_t late = (int16_t)(seq - change.sample);
    if (late < 0) {
      return;
    }
    if (late > 0) {
      outputLate = true;
    }
    setOutput(change.pin, change.val);
    if (timed) {
      eventTick = micros();
      eventIndex = seq - late;
      flags |= 1;
    }
    queueHead = (queueHead + 1) % OUTPUT_QUEUE_SIZE;
    queueCount--;
  }
}

// Set the outputs now or, if queued, right after the given sample is read
static void applyPinPairs(const char *pairs, bool queued = false, uint16_t sample = 0) {
  const char *p = pairs;
  while (*p != '\0') {
    while (*p == ' ' || *p == ',') {
      p++;
    }
    if (*p == '\0') {
      break;
    }

    const char *colon = strchr(p, ':');
    if (colon == nullptr) {
      break;
    }
    int pin = atoi(p);
    int val = atoi(colon + 1);

    if (pin >= 2 && pin < NUM_DIGITAL_PINS) {
      val = constrain(val, 0, 255);
      if (queued) {
        queueOutput(sample, pin, val);
      } else {
        setOutput(pin, val);
      }
    }

    const char *comma = strchr(colon + 1, ',');
    if (comma == nullptr) {
      break;
    }
    p = comma + 1;
  }
}

static void sendBinaryFrame(uint8_t mask) {
  uint8_t frame[46];
  uint8_t pos = 0;

  frame[pos++] = 0xAA;
  frame[pos++] = 0x55;
  frame[pos++] = mask;
  frame[pos++] = (uint8_t)(seq & 0xFF);
  frame[pos++] = (uint8_t)((seq >> 8) & 0xFF);

  // Snapshot the output in effect BEFORE the ADC scan.
  if (timed) {
    frame[2] |= 0x80;
    append(frame, pos, session);
    pos += 4;
    append(frame, pos, eventIndex);
    append(frame, pos, flags, 1);
    append(frame, pos, eventTick);
    uint32_t first = 0;
    uint16_t counts[6];
    uint8_t n = 0;
    for (uint8_t ch = 0; ch < 6; ++ch) {
      if (!(mask & (1 << ch))) continue;
      uint32_t tick = micros();
      counts[n] = analogRead(A0 + analogInputs[ch]);
      if (!n++) {
        first = tick;
        memcpy(frame + 9, &tick, 4);
      } else {
        append(frame, pos, tick - first, 2);
      }
    }
    memcpy(frame + pos, counts, 2 * n);
    pos += 2 * n;
  } else for (uint8_t ch = 0; ch < 6; ch++) {
    if ((mask >> ch) & 0x01) {
      uint16_t raw = (uint16_t)analogRead(A0 + analogInputs[ch]);
      frame[pos++] = (uint8_t)(raw & 0xFF);
      frame[pos++] = (uint8_t)((raw >> 8) & 0xFF);
    }
  }

  if (streaming) {
    applyDueOutputs();
  }
  if (outputLate) {
    frame[2] |= LATE_FLAG;
  }

  if (timed) {
    uint16_t crc = 0xffff;
    for (uint8_t i = 2; i < pos; ++i) crc = _crc_xmodem_update(crc, frame[i]);
    frame[pos++] = highByte(crc);
    frame[pos++] = lowByte(crc);
  } else {
  uint8_t cs = 0;
  for (uint8_t i = 2; i < pos; i++) {
    cs ^= frame[i];
  }
  frame[pos++] = cs;
  }

  Serial.write(frame, pos);
  seq++;
}

static bool ack(uint8_t status, uint32_t index, uint32_t tick) {
  if (Serial.availableForWrite() < 17) {
    stopAndZeroOutputs();
    return false;
  }
  uint8_t frame[17] = {0xa5, 0x5a};
  uint8_t pos = 2;
  append(frame, pos, session);
  append(frame, pos, index);
  append(frame, pos, tick);
  frame[pos++] = status;
  uint16_t crc = 0xffff;
  for (uint8_t i = 2; i < pos; ++i) crc = _crc_xmodem_update(crc, frame[i]);
  frame[pos++] = highByte(crc);
  frame[pos++] = lowByte(crc);
  Serial.write(frame, pos);
  return true;
}

static void failSchedule(uint8_t code) {
  if (mode == 'J') {
    if (running) {
      haltOutput();
      writeDigitalMask(0);
    }
    if (!outputStatus) outputStatus = code;
    return;
  }
  stopAndZeroOutputs();
  ack(code, seq, micros());
}

static uint32_t hexField(const char *p, uint8_t n) {
  uint32_t result = 0;
  while (n--) {
    char c = *p++;
    result = (result << 4) | (c <= '9' ? c - '0' : c - 'A' + 10);
  }
  return result;
}

static void applyControl(uint32_t index) {
  for (uint8_t p = 2; p <= 13; ++p)
    if (outputMask & (1 << (p - 2))) setOutput(p, duties[p]);
  eventTick = micros();
  eventIndex = index;
  flags = 1;
  pending = false;
}

// Timer1 is shared by mutually exclusive input and digital output sessions. Restore its PWM configuration
// before another operation. The ISR owns the next slot until it publishes it.
static volatile uint8_t produced, consumed, fault, wordIndex, muxIndex;
static volatile bool capturing;
static uint8_t muxList[6], width, wordsPerBlock, scansPerBlock;
static uint16_t slotUs;
static uint32_t scanNumber;
static volatile uint32_t blockTick;
#if defined(__AVR__)
static uint8_t oldA, oldB, oldADC, oldTrigger, oldMux;
static uint16_t oldTop, oldCompare;
#endif

// G2: the foreground publishes masks and drains timestamps. The timer only
// consumes committed masks and publishes ticks via atomic 8-bit cursors.
static volatile uint8_t outputHead, outputTail, reported;
static uint32_t acceptedMasks, confirmedMasks;
static bool retryPending, awaitingRefill, compactGrid;
#if defined(__AVR__)
static uint8_t oldInterrupts, pinCount;
static struct {
  volatile uint8_t *reg;
  uint8_t bit;
  uint16_t mask;
} fastPins[12];
#endif

static void writeDigitalMask(uint16_t bits) {
#if defined(__AVR__)
  if (pinCount == 1) {
    const auto &pin = fastPins[0];
    if (bits & pin.mask) *pin.reg |= pin.bit;
    else *pin.reg &= ~pin.bit;
    return;
  }
  for (uint8_t i = 0; i < pinCount; ++i) {
    const auto &pin = fastPins[i];
    if (bits & pin.mask) *pin.reg |= pin.bit;
    else *pin.reg &= ~pin.bit;
  }
#else
  for (uint8_t i = 0; i < 12; ++i)
    if (outputMask & (1 << i)) digitalWrite(i + 2, bits & (1 << i) ? 255 : 0);
#endif
}

static void haltOutput() {
  if (mode != 'J' || !running) return;
#if defined(__AVR__)
  uint8_t saved = SREG;
  cli();
  TIMSK1 = 0;
  TCCR1B = 0;
  TCCR1A = oldA;
  OCR1A = oldTop;
  TCNT1 = 0;
  TIFR1 = _BV(OCF1A);
  TIMSK1 = oldInterrupts;
  TCCR1B = oldB;
  SREG = saved;
#endif
  running = false;
}

static void outputTick() {
  const uint32_t now = micros();
  const uint8_t head = outputHead;
  if ((int32_t)(now - nextTick) >= (int32_t)periodUs) outputStatus = 4;
  else if (seq == total) outputStatus = 5;
  else if (head == outputTail) outputStatus = 1;
  else if ((uint8_t)(head - reported) >= 64) outputStatus = 8;
  else {
    writeDigitalMask(storage.output.masks[head]);
    storage.output.ticks[head & 63] = micros();
    outputHead = head + 1;
    ++seq;
    nextTick += periodUs;
    return;
  }
  writeDigitalMask(0);
#if defined(__AVR__)
  TIMSK1 = 0;
#endif
}

#if defined(__AVR__)
ISR(TIMER1_COMPA_vect) {
  outputTick();
}
#endif

static void startOutput() {
#if defined(__AVR__)
  pinCount = 0;
  for (uint8_t p = 2; p <= 13; ++p) {
    uint16_t mask = 1 << (p - 2);
    if (!(mask & outputMask)) continue;
    pinMode(p, OUTPUT);
    digitalWrite(p, LOW);
    fastPins[pinCount++] = {portOutputRegister(digitalPinToPort(p)), digitalPinToBitMask(p), mask};
  }
  uint8_t saved = SREG;
  cli();
  oldA = TCCR1A;
  oldB = TCCR1B;
  oldTop = OCR1A;
  oldInterrupts = TIMSK1;
  TCCR1B = TCCR1A = 0;
  TCNT1 = 0;
  OCR1A = 2UL * periodUs - 1;
  TIFR1 = _BV(OCF1A);
  TIMSK1 = _BV(OCIE1A);
#endif
  running = true;
  nextTick = micros() + periodUs;
#if defined(__AVR__)
  TCCR1B = _BV(WGM12) | _BV(CS11);
  SREG = saved;
#endif
}

static void drainOutput() {
  uint8_t status = outputStatus;
  const bool retry = retryPending && !status;
  uint8_t count = outputHead - reported;
  if (retry) {
    retryPending = false;
    status = 6;
    count = 0;
  }
  // Hold the last block until the last sample has lasted a full period.
  uint8_t limit = compactGrid && periodUs <= 100 && total - confirmedMasks >= 32 ? 32 : 16;
  if (!status && (count < limit || confirmedMasks + limit == total)) return;
  if (count > limit) {
    count = limit;
    status = 0;
  }
  uint8_t frame[48] = {0xa5, 'G'};
  uint8_t pos = 2;
  append(frame, pos, session);
  append(frame, pos, retry ? acceptedMasks : confirmedMasks);
  frame[pos++] = status;
  frame[pos++] = count;
  // At most 16 periods of 4000 us fit in an unsigned 16-bit offset.
  if (count) {
    uint32_t first = storage.output.ticks[reported & 63];
    append(frame, pos, first);
    // Pack deviations in 4 us ticks only when every offset is exactly representable.
    bool compact = (count == 16 || count == 32) && (compactGrid || !(periodUs & 3));
    uint16_t expected = 0;
    for (uint8_t i = 1; compact && i < count; ++i) {
      expected += periodUs;
      int16_t delta = storage.output.ticks[(reported + i) & 63] - first - (expected & ~3U);
      compact = delta >= -32 && delta <= 28 && !(delta & 3);
      if (compact) frame[pos + i/2] |= (uint8_t)(delta/4 + 8) << (4 * (i & 1));
    }
    if (compact) {
      frame[11] |= 0x80;
      pos += count / 2;
    } else {
      if (count > 16) {
        frame[10] = status = 0;
        frame[11] = count = 16;
      }
      for (uint8_t i = 1; i < count; ++i)
        append(frame, pos, storage.output.ticks[(reported + i) & 63] - first, 2);
    }
  }
  reported += count;
  confirmedMasks += count;
  if (status && !retry) stopAndZeroOutputs();
  uint16_t crc = 0xffff;
  for (uint8_t i = 2; i < pos; ++i) crc = _crc_xmodem_update(crc, frame[i]);
  frame[pos++] = highByte(crc);
  frame[pos++] = lowByte(crc);
  Serial.write(frame, pos);
}

static void haltADC() {
  if (!capturing) return;
#if defined(__AVR__)
  uint8_t saved = SREG;
  cli();
  TCCR1B = 0;
  ADCSRA = 0;
  ADCSRB = oldTrigger;
  ADMUX = oldMux;
  ADCSRA = oldADC | _BV(ADIF);
  TCCR1A = oldA;
  OCR1A = oldTop;
  OCR1B = oldCompare;
  TCNT1 = 0;
  TCCR1B = oldB;
  SREG = saved;
#endif
  capturing = false;
}

// X1 reserves the last block for a 128-byte duty FIFO. Each completed
// scan stores its write offset after the raw ADC words (zero = no change).
static uint8_t ringSlots, scanChannel, scanOffset, xDivider, xPins[12], xCount;
static uint8_t initialDuty, lastDuty;
static volatile uint8_t nextDuty;
static volatile uint32_t nextEdge;
static volatile bool edgePending;
static bool dense, binaryDuty, zeroTrial;
static uint32_t actionScan;

static volatile uint8_t *dutyQueue() {
  return (volatile uint8_t *)storage.blocks[RING_SIZE - 1].data;
}

static bool conflictsPWM(uint8_t pin, uint8_t duty) {
#if defined(__AVR__)
  uint8_t timer = digitalPinToTimer(pin);
  return duty && duty != 255 && (timer == TIMER1A || timer == TIMER1B);
#else
  return duty && duty != 255 && (pin == 9 || pin == 10);
#endif
}

static void applyScanOutput(uint8_t slot) {
  volatile uint8_t *offsets = (volatile uint8_t *)(storage.blocks[slot].data + wordsPerBlock);
  uint8_t position = scanOffset;
  offsets[position] = 0;
  uint8_t duty = initialDuty;
  if (dense) {
    if (actionScan >= total) return;
    if (outputHead == outputTail) {
      fault = 4;
      return;
    }
    duty = dutyQueue()[outputHead & 127];
    if (binaryDuty) {
      duty = duty & (1 << (actionScan & 7)) ? 255 : 0;
      if ((actionScan & 7) == 7) ++outputHead;
    } else ++outputHead;
    // Exercise a write on every benchmark scan without exciting the plant.
    if (zeroTrial) duty = 0;
    else if (actionScan && duty == lastDuty) return;
    lastDuty = duty;
  } else if (actionScan) {
    if (!edgePending) return;
    if (actionScan < nextEdge) return;
    if (actionScan != nextEdge) {
      fault = 8;
      return;
    }
    duty = nextDuty;
    edgePending = false;
  }
#if defined(__AVR__)
  if (binaryDuty) writeDigitalMask(duty != 0);
  else
#endif
  for (uint8_t i = 0; i < xCount; ++i) setOutput(xPins[i], duty);
#if defined(__AVR__)
  uint16_t delta = (TCNT1 + 1U) >> 1;
  if ((TIFR1 & _BV(OCF1B)) || delta >= slotUs || delta >= 255) {
    fault = 8;
    return;
  }
  offsets[position] = delta + 1;
#else
  offsets[position] = 1;
#endif
}

static void captureWord(uint16_t value) {
  if (fault) return;
  uint8_t slot = produced;
  uint8_t next = slot + 1 == ringSlots ? 0 : slot + 1;
  if (next == consumed) {
    fault = 1;
    return;
  }
  if (!wordIndex || wordIndex == wordsPerBlock - 1) {
    uint32_t anchor = micros();
#if defined(__AVR__)
    // OCF1B at TOP. The next timer tick starts at zero, at 2 MHz.
    anchor -= (TCNT1 + 1U) >> 1;
#endif
    // Validate the final conversion before publishing, even if the host
    // stops immediately after this block and there is no next anchor.
    if (wordIndex || scanNumber) {
      uint32_t expected = wordIndex ? wordIndex * slotUs : scansPerBlock * periodUs;
      int32_t drift = anchor - blockTick - expected;
      if (drift < -4 || drift > 4) {
        fault = 2;
        return;
      }
    }
    if (!wordIndex) {
      blockTick = anchor;
      storage.blocks[slot].tick = anchor;
      storage.blocks[slot].first = scanNumber;
    }
  }
  storage.blocks[slot].data[wordIndex++] = value;
  if (mode == 'X' && ++scanChannel == width) {
    scanChannel = 0;
    applyScanOutput(slot);
    ++actionScan;
    if (++scanOffset == scansPerBlock) scanOffset = 0;
    if (fault) return;
  }
  if (wordIndex == wordsPerBlock) {
    wordIndex = 0;
    scanNumber += scansPerBlock;
    produced = next;
  }
}

#if defined(__AVR__)
static inline void selectMux(uint8_t input) {
#if defined(MUX5)
  if (input & 8) ADCSRB |= _BV(MUX5);
  else ADCSRB &= ~_BV(MUX5);
#endif
  ADMUX = _BV(REFS0) | (input & 7);
}

ISR(ADC_vect) {
  uint16_t value = ADC;
  if (width > 1) {
    if (++muxIndex == width) muxIndex = 0;
    selectMux(muxList[muxIndex]);
  }
  TIFR1 = _BV(OCF1B);
  captureWord(value);
}
#else
extern "C" void conversion(uint32_t dt, uint16_t value) {
  tick += dt;
  if (capturing) captureWord(value);
}
#endif

static bool startADC(uint8_t divider) {
  if (!streamMask || streamMask > 63 || !scansPerBlock || divider < 4 || divider > 7) return false;
  width = 0;
  for (uint8_t i=0; i<6; i++) {
    if (!(streamMask & (1 << i))) continue;
#if defined(ARDUINO_AVR_LEONARDO)
    muxList[width++] = analogPinToChannel(analogInputs[i]);
#else
    muxList[width++] = analogInputs[i];
#endif
  }
  if (periodUs % width || periodUs / width > 32768 || scansPerBlock > BLOCK_WORDS / width) return false;
  slotUs = periodUs / width;
  if (slotUs < ((27U << (divider - 4)) + 1) / 2 + 3) return false;
  wordsPerBlock = width * scansPerBlock;
  ringSlots = RING_SIZE;
  if (mode == 'X') {
    if (2 * wordsPerBlock + scansPerBlock > 2 * BLOCK_WORDS) return false;
    if (dense) --ringSlots;
    scanChannel = scanOffset = actionScan = 0;
  }
  produced = consumed = wordIndex = muxIndex = fault = 0;
  scanNumber = 0;
  capturing = true;
#if defined(__AVR__)
  oldA = TCCR1A;
  oldB = TCCR1B;
  oldTop = OCR1A;
  oldCompare = OCR1B;
  oldADC = ADCSRA;
  oldTrigger = ADCSRB;
  oldMux = ADMUX;
  TCCR1B = TCCR1A = 0;
  TCNT1 = 0;
  OCR1A = OCR1B = 2UL * slotUs - 1;
  ADCSRA = 0;
  ADCSRB = 0;
  selectMux(muxList[0]);
  ADCSRA = _BV(ADEN) | _BV(ADSC) | divider;
  while (ADCSRA & _BV(ADSC)) {}  // discard the first 25-cycle conversion
  TIFR1 = _BV(OCF1B);
  ADCSRB |= _BV(ADTS2) | _BV(ADTS0);
  ADCSRA = _BV(ADEN) | _BV(ADATE) | _BV(ADIE) | _BV(ADIF) | divider;
  TCCR1B = _BV(WGM12) | _BV(CS11);
#endif
  return true;
}

static bool packedADC;

static void drainADC() {
  uint8_t slot = consumed;
  uint8_t depth = produced;
  depth = depth >= slot ? depth - slot : depth + ringSlots - slot;
  if (!depth && !fault) return;
  volatile ScanBlock &b = storage.blocks[slot];
  uint8_t *frame = (uint8_t *)&b;
  frame[0] = 0xd4;
  frame[1] = 0x4b;
  b.nonce = session;
  b.period = periodUs;
  b.mask = streamMask;
  b.count = scansPerBlock;
  b.error = fault;
  b.depth = depth;
  uint8_t end = 20 + 2 * wordsPerBlock;
  if (packedADC) {
    // Four low bytes followed by the four high pairs. Read before overwriting.
    end = 20;
    for (uint8_t i = 20; i < 20 + 2 * wordsPerBlock; i += 8) {
      uint8_t high = frame[i+1] | (frame[i+3] << 2) | (frame[i+5] << 4) | (frame[i+7] << 6);
      frame[end++] = frame[i];
      frame[end++] = frame[i+2];
      frame[end++] = frame[i+4];
      frame[end++] = frame[i+6];
      frame[end++] = high;
    }
  }
  if (mode == 'X') {
    uint8_t *offsets = frame + 20 + 2 * wordsPerBlock;
    if (dense) {
      if (packedADC) memmove(frame + end, offsets, scansPerBlock);
      end += scansPerBlock;
    } else {
      // A preloaded step has at most two writes, including the initial level.
      uint8_t edges[4] = {}, pos = 0;
      for (uint8_t i = 0; i < scansPerBlock; ++i) {
        if (!offsets[i]) continue;
        if (pos == 4) {
          b.error = 8;
          break;
        }
        edges[pos++] = i;
        edges[pos++] = offsets[i];
      }
      memcpy(frame + end, edges, 4);
      end += 4;
    }
  }
  uint16_t crc = 0xffff;
  for (uint8_t i=2; i<end; ++i) crc = _crc_xmodem_update(crc, frame[i]);
  frame[end] = highByte(crc);
  frame[end+1] = lowByte(crc);
  Serial.write(frame, end + 2);
  if (b.error) stopAndZeroOutputs();
  else consumed = slot + 1 == ringSlots ? 0 : slot + 1;
}

static void commitControl(uint32_t index) {
  if (running && (int32_t)(micros()-nextTick) >= 0) return failSchedule(4);
  if (mode == 'C') {
    applyControl(index);
    ack(0, index, eventTick);
  } else {
    pending = true;
    if (!running) nextTick = micros();
    running = true;
  }
}

// Binary control reply: 0xfe, pin count, session, cycle, (pin,duty)*, CRC16.
static void compactControl(const uint8_t *p, uint8_t len) {
  uint16_t crc = 0xffff;
  for (uint8_t i=0; i<len-2; i++) crc = _crc_xmodem_update(crc, p[i]);
  uint32_t nonce, index;
  memcpy(&nonce, p+2, 4);
  memcpy(&index, p+6, 4);
  if (p[len-2] != highByte(crc) || p[len-1] != lowByte(crc) || nonce != session ||
      (mode == 'C' ? (!pending || index != seq-1) : (mode != 'D' || pending || index != seq)))
    return failSchedule(3);
  outputMask = 0;
  for (uint8_t i=10; i<len-2; i+=2) {
    uint8_t pin = p[i];
    if (pin < 2 || pin > 13 || (outputMask & (1 << (pin-2)))) return failSchedule(3);
    outputMask |= 1 << (pin-2);
    duties[pin] = p[i+1];
  }
  commitControl(index);
}

// Discard a damaged refill without moving either queue cursor. Only an
// already running timer can request a retry, and its deadline still applies.
static void damagedCommand() {
  if (mode != 'J' || !running || acceptedMasks == total) return failSchedule(3);
  if (!awaitingRefill) retryPending = awaitingRefill = true;
}

static void scheduleCommand(const char *cmd) {
  uint8_t n = strlen(cmd);
  if (!timed || streaming || n < 22) return damagedCommand();
  uint16_t crc = 0xffff;
  for (uint8_t i = 0; i < n; ++i) {
    char c = cmd[i];
    if (i >= 2 && !(c >= '0' && c <= '9') && !(c >= 'A' && c <= 'F'))
      return damagedCommand();
    if (i < n - 4) crc = _crc_xmodem_update(crc, c);
  }
  if (crc != hexField(cmd+n-4, 4)) return damagedCommand();
  if (hexField(cmd+2, 8) != session) return failSchedule(3);
  char op = cmd[1];
  uint32_t index = hexField(cmd+10, 8);
  const char *data = cmd+18;
  n -= 22;
  if (mode == 'X') {
    if (op == 'R' && !capturing && !n && !index && (!dense || outputTail)) {
      if (!startADC(xDivider)) failSchedule(3);
      return;
    }
    if (op == 'P' && dense && binaryDuty && n >= 4) {
      uint8_t count = hexField(data, 2);
      uint8_t bytes = (count + 7) / 8;
      if (!count || count > 128 || n != 2 + 2 * bytes || index != acceptedMasks ||
          count > total-index || ((count & 7) && count != total-index) ||
          (uint8_t)(outputTail-outputHead) + bytes > 128) return failSchedule(3);
      uint8_t tail = outputTail;
      for (uint8_t i = 0; i < bytes; ++i)
        dutyQueue()[tail++ & 127] = hexField(data+2+2*i, 2);
      acceptedMasks += count;
      outputTail = tail;
      return;
    }
    if (binaryDuty || op != 'L' || !n || n % 2) return failSchedule(3);
    if (!dense) {
      if (edgePending || !index || n != 2) return failSchedule(3);
      nextDuty = hexField(data, 2);
      for (uint8_t i = 0; i < xCount; ++i)
        if (conflictsPWM(xPins[i], nextDuty)) return failSchedule(3);
      nextEdge = index;
      edgePending = true;
      return;
    }
    if (index != acceptedMasks || n/2 > total - index ||
        (uint8_t)(outputTail - outputHead) + n/2 > 128) return failSchedule(3);
    uint8_t tail = outputTail;
    for (uint8_t i = 0; i < n; i += 2) {
      uint8_t duty = hexField(data+i, 2);
      if (conflictsPWM(xPins[0], duty)) return failSchedule(3);
      dutyQueue()[tail++ & 127] = duty;
    }
    acceptedMasks += n/2;
    outputTail = tail;
    return;
  }
  if (!mode) {
    if (op == 'X' && !queueCount && n >= 20 && n <= 42 && !(n % 2)) {
      periodUs = hexField(data, 4);
      streamMask = hexField(data+4, 2);
      xDivider = hexField(data+6, 2);
      scansPerBlock = hexField(data+8, 2);
      uint8_t bits = hexField(data+10, 2);
      packedADC = bits == 10;
      if (packedADC ? scansPerBlock % 4 : bits != 16) return failSchedule(3);
      initialDuty = hexField(data+12, 2);
      nextDuty = hexField(data+14, 2);
      uint8_t kind = hexField(data+16, 2);
      zeroTrial = kind == 7;
      if (kind > 3 && !zeroTrial) return failSchedule(3);
      dense = kind & 1;
      binaryDuty = kind & 2;
      if (binaryDuty && ((initialDuty && initialDuty != 255) || (nextDuty && nextDuty != 255)))
        return failSchedule(3);
      xCount = (n - 18) / 2;
      if (dense && (xCount != 1 || !index)) return failSchedule(3);
      for (uint8_t i = 0; i < xCount; ++i) {
        uint8_t pin = hexField(data+18+2*i, 2);
        if (pin < 2 || pin >= NUM_DIGITAL_PINS || conflictsPWM(pin, initialDuty)
            || conflictsPWM(pin, nextDuty)) return failSchedule(3);
        xPins[i] = pin;
      }
#if defined(__AVR__)
      if (binaryDuty) {
        pinCount = xCount;
        for (uint8_t i = 0; i < xCount; ++i) {
          uint8_t pin = xPins[i];
          setOutput(pin, 0);
          fastPins[i] = {portOutputRegister(digitalPinToPort(pin)), digitalPinToBitMask(pin), 1};
        }
      }
#endif
      outputHead = outputTail = acceptedMasks = 0;
      total = nextEdge = index;
      edgePending = index && !dense;
      mode = 'X';
      return;
    }
    if (op == 'U' && !n && (index == 500000 || index == 1000000 || index == 2000000)) {
      setLink(index);
      return;
    }
    if (op == 'E' && !n) {
      awaitingEcho = false;
      ack(0, index, micros());
      return;
    }
    if (op == 'F' && (n == 10 || n == 12) && !index && !queueCount) {
      packedADC = n == 12;
      if (packedADC && (hexField(data+10, 2) != 10 || hexField(data+8, 2) % 4))
        return failSchedule(3);
      periodUs = hexField(data, 4);
      streamMask = hexField(data+4, 2);
      scansPerBlock = hexField(data+8, 2);
      mode = 'F';
      if (!startADC(hexField(data+6, 2))) failSchedule(3);
      return;
    }
    bool digital = op == 'G' || op == 'J';
    if (!(digital ? n == 19 : (op == 'C' || op == 'D') && n == 10))
      return failSchedule(3);
    periodUs = hexField(data, 8);
    if (!periodUs || (op != 'J' && periodUs < 100) || periodUs > 0x7fffffffUL) return failSchedule(3);
    mode = op;
    seq = index;
    queueHead = queueCount = flags = 0;
    if (digital) {
      if (mode == 'J') {
        outputHead = outputTail = reported = outputStatus = 0;
        acceptedMasks = confirmedMasks = 0;
        retryPending = awaitingRefill = false;
        if (periodUs > 4000) return failSchedule(3);
      }
      outputMask = hexField(data+8, 3);
      total = hexField(data+11, 8);
      if (!outputMask || !total || index) return failSchedule(3);
    } else {
      streamMask = hexField(data+8, 2);
      if (!streamMask || streamMask > 63) return failSchedule(3);
      running = mode == 'C';
      nextTick = micros();
    }
    return;
  }
  if (mode == 'J') {
    if (outputStatus) return;
    if (op == 'R' && !running && !n && !index && acceptedMasks) return startOutput();
    if (op == 'K' || op == 'L') {
      if (running && index > acceptedMasks) return damagedCommand();
      awaitingRefill = false;
      // One 16-bit word per selected pin, earliest sample in bit zero.
      if (index != acceptedMasks || index >= total) return failSchedule(3);
      const uint8_t batch = op == 'L' ? 64 : 16;
      uint8_t count = total - index < batch ? total - index : batch;
      if ((uint8_t)(outputTail - outputHead) + count > 240) return failSchedule(7);
      if (op == 'L') {
        // Interleave words by ascending pin. Publish only after the entire refill.
        uint16_t second = outputMask & (outputMask - 1);
        uint16_t first = outputMask ^ second;
        if (!running || (second & (second - 1)) || n != (second ? 8 : 4) * ((count + 15) / 16))
          return failSchedule(3);
        uint16_t a = 0, b = 0;
        for (uint8_t i = 0; i < count; ++i) {
          if (!(i & 15)) {
            a = hexField(data, 4);
            data += 4;
            if (second) {
              b = hexField(data, 4);
              data += 4;
            }
          }
          storage.output.masks[(uint8_t)(outputTail + i)] = (a & 1 ? first : 0) | (b & 1 ? second : 0);
          a >>= 1;
          b >>= 1;
        }
        acceptedMasks += count;
        outputTail += count;
        return;
      }
      for (uint8_t i = 0; i < count; ++i) storage.output.masks[(outputTail + i) & 255] = 0;
      for (uint16_t bit = 1; bit <= 0x800; bit <<= 1) {
        if (!(bit & outputMask)) continue;
        if (n < 4) return failSchedule(3);
        uint16_t word = hexField(data, 4);
        data += 4;
        n -= 4;
        for (uint8_t i = 0; i < count; ++i, word >>= 1)
          if (word & 1) storage.output.masks[(outputTail + i) & 255] |= bit;
      }
      if (n) return failSchedule(3);
      acceptedMasks += count;
      outputTail += count;
      return;
    }
    if (op != 'B' || index != acceptedMasks || !n || n % 3 || n/3 > total - index)
      return failSchedule(3);
    if ((uint8_t)(outputTail - outputHead) + n/3 > 240) return failSchedule(7);
    for (uint8_t i = 0; i < n; i += 3)
      storage.output.masks[(outputTail + i/3) & 255] = hexField(data+i, 3);
    acceptedMasks += n/3;
    outputTail += n/3;
    return;
  }
  if (mode == 'G') {
    if (op == 'R' && !running && !n && !index && queueCount) {
      running = true;
      nextTick = micros();
      return;
    }
    if (op != 'B' || index != seq + queueCount || !n || n % 3 || index > total || n/3 > total-index)
      return failSchedule(3);
    if (queueCount + n/3 > 64) return failSchedule(2);
    for (uint8_t i = 0; i < n; i += 3) {
      storage.digital[(queueHead + queueCount++) & 63] = hexField(data+i, 3);
    }
    return;
  }
  if (op != 'A' || !n || n % 3 || (mode == 'C' ? (!pending || index != seq-1) : (pending || index != seq)))
    return failSchedule(3);
  outputMask = 0;
  for (uint8_t i = 0; i < n; i += 3) {
    uint8_t pin = hexField(data+i, 1);
    if (pin < 2 || pin > 13 || (outputMask & (1 << (pin-2)))) return failSchedule(3);
    outputMask |= 1 << (pin-2);
    duties[pin] = hexField(data+i+1, 2);
  }
  commitControl(index);
}

static void serviceSchedule() {
  if (!running) return;
  int32_t late = (int32_t)(micros()-nextTick);
  if (late < 0) return;
  nextTick += periodUs;
  if ((uint32_t)late >= periodUs) return failSchedule(4);
  if (mode == 'G') {
    if (seq == total) {
      stopAndZeroOutputs();
      ack(5, seq, micros());
      return;
    }
    if (!queueCount) return failSchedule(1);
    uint16_t bits = storage.digital[queueHead];
    queueHead = (queueHead + 1) & 63;
    --queueCount;
    for (uint8_t i = 0; i < 12; ++i)
      if (outputMask & (1 << i)) setOutput(i+2, bits & (1 << i) ? 255 : 0);
    ack(0, seq++, micros());
  } else {
    if (pending != (mode == 'D') || Serial.availableForWrite() < 46) return failSchedule(4);
    if (pending) applyControl(seq);
    else pending = true;
    sendBinaryFrame(streamMask);
  }
}

static void handleCommand(char *cmd) {
  // Trim leading whitespace
  while (*cmd == ' ' || *cmd == '\t') {
    cmd++;
  }
  if (*cmd == '\0') {
    return;
  }

  if (!strcmp(cmd, "0")) {
    stopAndZeroOutputs();
    setLink(500000);
    return;
  }
  if (*cmd == '!') return scheduleCommand(cmd);
  if (mode == 'J' && running) return damagedCommand();  // Lost packet prefix
  if (mode) return failSchedule(3);
  if (!strcmp(cmd, "HX")) {
    Serial.println(F("PYDAQ4-X1"));
    return;
  }
  if (!strcmp(cmd, "HADC")) {
    Serial.println(F("PYDAQ4-ADC10"));
    return;
  }
  if (!strcmp(cmd, "H2") || !strcmp(cmd, "H2F") || !strcmp(cmd, "H2C")) {
    compactGrid = cmd[2] == 'C';
    Serial.println(F("PYDAQ4-G2"));
    return;
  }
  if (!strcmp(cmd, "H")) {
    Serial.println(F("PYDAQ3-S1"));
    return;
  }

  if (cmd[0] == 'T' && cmd[1] == ':' && !streaming) {
    stopAndZeroOutputs();
    session = strtoul(cmd + 2, nullptr, 10);
    timed = true;
    seq = eventIndex = eventTick = 0;
    analogRead(A0); // warm up the ADC
    Serial.print(F("PYDAQ3,"));
    Serial.print(session);
#if defined(ARDUINO_AVR_UNO)
    Serial.print(F(",UNO"));
#elif defined(ARDUINO_AVR_NANO)
    Serial.print(F(",NANO"));
#elif defined(ARDUINO_AVR_MEGA2560)
    Serial.print(F(",MEGA2560"));
#elif defined(ARDUINO_AVR_MEGA)
    Serial.print(F(",MEGA1280"));
#elif defined(ARDUINO_AVR_LEONARDO)
    Serial.print(F(",LEONARDO"));
#else
    Serial.print(F(",UNKNOWN"));
#endif
    Serial.print(',');
    Serial.print(NUM_ANALOG_INPUTS);
    Serial.print(',');
    Serial.println(NUM_DIGITAL_PINS);
    return;
  }

  if (cmd[0] == 'A' && cmd[1] == ':') {
    const char *p = cmd + 2;
    for (uint8_t ch = 0; ch < 6 && *p != '\0'; ch++) {
      int input = atoi(p);
      if (input >= 0 && input < NUM_ANALOG_INPUTS) {
        analogInputs[ch] = (uint8_t)input;
#if defined(__AVR__) && defined(ARDUINO_AVR_LEONARDO)
        // A6..A11 are also digital pins driven low by the stop command.
        pinMode(A0 + input, INPUT);
#endif
      }
      p = strchr(p, ',');
      if (p == nullptr) {
        break;
      }
      p++;
    }
    return;
  }

  if (cmd[0] == 'V' && cmd[1] == '\0') {
    Serial.print(F("PYDAQ2.1"));
    Serial.println(F(",PYDAQ4.1"));
    return;
  }

  if (cmd[0] == 'S' && cmd[1] == ':') {
    const char *comma = strchr(cmd + 2, ',');
    if (comma != nullptr) {
      long pUs = atol(cmd + 2);
      int mask = atoi(comma + 1) & 0x3F;
#if defined(__AVR__)
      const char *clock = strchr(comma + 1, ',');
      if (clock && (clock[1] == '7' || clock[1] == '4'))
        ADCSRA = (ADCSRA & ~7) | (clock[1] - '0');
#endif
      if (pUs < 100) {
        pUs = 100;
      }
      periodUs = (uint32_t)pUs;
      streamMask = (uint8_t)mask;
      seq = 0;
      nextTick = micros();
      streaming = (streamMask != 0);
    }
    return;
  }

  if (cmd[0] == 'W' && cmd[1] == ':') {
    applyPinPairs(cmd + 2);
    if (timed) {
      eventIndex = seq - 1;
      eventTick = micros();
      flags |= 1;
    }
    return;
  }

  if (cmd[0] == 'Q' && cmd[1] == ':') {
    const char *comma = strchr(cmd + 2, ',');
    if (comma != nullptr) {
      applyPinPairs(comma + 1, true, (uint16_t)atol(cmd + 2));
    }
    return;
  }

  if (cmd[0] == 'P' && cmd[1] == ':') {
    if (timed) {
      const char *request = strchr(cmd + 2, ',');
      if (!request) return;
      seq = strtoul(request + 1, nullptr, 10);
    }
    const char *pipe = strchr(cmd + 2, '|');
    uint8_t mask = (uint8_t)(atoi(cmd + 2) & 0x3F);
    if (pipe != nullptr) {
      applyPinPairs(pipe + 1);
      if (timed) {
        eventIndex = seq;
        eventTick = micros();
        flags |= 1;
      }
    }
    if (mask != 0) {
      sendBinaryFrame(mask);
    }
    return;
  }

  // Fallback for direct "<pin>:<val>,..." actuation commands
  if (strchr(cmd, ':') != nullptr) {
    applyPinPairs(cmd);
  }
}

static void pollSerialCommands() {
  static bool discard;
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (mode != 'J') linkStarted = micros();
    // A late binary action can arrive after the watchdog cleared the mode.
    // Consume the entire packet so its bytes cannot become text commands.
    if (!discard && (uint8_t)(cmdLen ? cmdBuf[0] : c) == 0xfe) {
      cmdBuf[cmdLen++] = c;
      if (cmdLen == 2 && (!c || (uint8_t)c > 12)) {
        cmdLen = 0;
        failSchedule(3);
      } else if (cmdLen >= 2 && cmdLen == 12 + 2 * cmdBuf[1]) {
        compactControl((const uint8_t*)cmdBuf, cmdLen);
        cmdLen = 0;
      }
      continue;
    }
    if (c == '\r' || c == '\n') {
      discard = false;
      if (cmdLen > 0) {
        cmdBuf[cmdLen] = '\0';
        handleCommand(cmdBuf);
        cmdLen = 0;
      }
    } else if (discard) {
      continue;
    } else if (cmdLen < (CMD_BUF_SIZE - 1)) {
      cmdBuf[cmdLen++] = c;
    } else {
      discard = true;
      stopAndZeroOutputs();
      cmdLen = 0;
    }
  }
}

void setup() {
  Serial.begin(500000);
  Serial.setTimeout(10);

#if defined(__AVR__) && defined(ADCSRA)
  // ADC prescaler = 64 (250 kHz ADC clock @ 16 MHz -> ~56 us per analogRead)
  ADCSRA = (ADCSRA & ~0x07) | 0x06;
#endif
}

void loop() {
  if (baud != 500000 && !mode && !streaming &&
      micros() - linkStarted > (awaitingEcho ? 500000UL : 2000000UL)) setLink(500000);
  pollSerialCommands();
  if (capturing) return drainADC();
  if (mode == 'J') {
#ifndef __AVR__
    if (running && !outputStatus && (int32_t)(micros()-nextTick) >= 0) outputTick();
#endif
    return drainOutput();
  }
  serviceSchedule();

  if (streaming) {
    uint32_t now = micros();
    if ((int32_t)(now - nextTick) >= 0) {
      nextTick += periodUs;
      // Too late to catch up: skip samples, but count them so the PC knows they are missing
      int32_t late = (int32_t)(now - nextTick);
      if (late > (int32_t)(periodUs * 2)) {
        uint32_t skipped = (uint32_t)late / periodUs;
        nextTick += skipped * periodUs;
        seq += skipped;
      }
      sendBinaryFrame(streamMask);
    }
  }
}
