/*
 * PyDAQ Firmware PYDAQ3 (also supports PYDAQ2.1) — High-Speed Hardware-Timed Binary Protocol
 * Author: Samir Angelo Milani Martins
 * - https://www.samirmartins.com.br
 * - https://www.github.com/samirmartins/
 *
 * Features:
 * - 500000 baud (0.0% UART clock error at 16 MHz on ATmega328P)
 * - ADC prescaler 64 on AVR (~56 us per analogRead, 2x faster)
 * - Drift-free micros() accumulator timing (preserves all 6 PWM pins D3/5/6/9/10/11)
 * - Zero dynamic String allocations (fixed char buffer)
 * - UART pin protection (D0/D1 never touched; D2..D13 constrained to 0..255)
 *
 * Commands (PC -> Arduino, terminated by '\n'):
 *   V                        -> Handshake: replies "PYDAQ2.1\n"
 *   S:<period_us>,<ai_mask>  -> Start hardware-timed binary streaming
 *   W:<pin>:<val>,...        -> Update digital/PWM outputs (D2..D13)
 *   <pin>:<val>,...          -> Legacy alias for W:
 *   Q:<sample>,<pin>:<val>,... -> Same, but only right after the given sample of the stream is read
 *   P:<ai_mask>[|<pin>:<val>,...] -> Actuate (optional) and return 1 binary frame
 *   0                        -> Stop streaming and set D2..D13 LOW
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

static const uint8_t ANALOG_PINS[6] = {A0, A1, A2, A3, A4, A5};
static const uint8_t CMD_BUF_SIZE = 128; // fits a command with the 12 output pins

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
static OutputChange queue[OUTPUT_QUEUE_SIZE];
static uint8_t queueHead = 0;
static uint8_t queueCount = 0;
static bool outputLate = false;

static void stopAndZeroOutputs() {
  streaming = timed = false;
  flags = 0;
  queueCount = 0;
  outputLate = false;
  // Stop command: Turn off usable actuator pins (D2 to D13), preserving UART RX/TX (D0/D1)
  for (int i = 2; i <= 13; i++) {
    pinMode(i, OUTPUT);
    digitalWrite(i, LOW);
  }
}

static void setOutput(uint8_t pin, uint8_t val) {
  pinMode(pin, OUTPUT);
  analogWrite(pin, val);
}

static void queueOutput(uint16_t sample, uint8_t pin, uint8_t val) {
  if (queueCount == OUTPUT_QUEUE_SIZE) {
    flags |= 2;
    outputLate = true;
    return;
  }
  OutputChange &change = queue[(uint8_t)(queueHead + queueCount) % OUTPUT_QUEUE_SIZE];
  change.sample = sample;
  change.pin = pin;
  change.val = val;
  queueCount++;
}

static void applyDueOutputs() {
  while (queueCount > 0) {
    const OutputChange &change = queue[queueHead];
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

    char *colon = strchr(p, ':');
    if (colon == nullptr) {
      break;
    }
    int pin = atoi(p);
    int val = atoi(colon + 1);

    if (pin >= 2 && pin <= 13) {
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
      counts[n] = analogRead(ANALOG_PINS[ch]);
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
      uint16_t raw = (uint16_t)analogRead(ANALOG_PINS[ch]);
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

static void handleCommand(char *cmd) {
  // Trim leading whitespace
  while (*cmd == ' ' || *cmd == '\t') {
    cmd++;
  }
  if (*cmd == '\0') {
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
    Serial.println(F(",UNO"));
#elif defined(ARDUINO_AVR_NANO)
    Serial.println(F(",NANO"));
#elif defined(ARDUINO_AVR_MEGA2560)
    Serial.println(F(",MEGA2560"));
#elif defined(ARDUINO_AVR_MEGA)
    Serial.println(F(",MEGA1280"));
#elif defined(ARDUINO_AVR_LEONARDO)
    Serial.println(F(",LEONARDO"));
#else
    Serial.println(F(",UNKNOWN"));
#endif
    return;
  }

  if (cmd[0] == 'V' && cmd[1] == '\0') {
    Serial.println(F("PYDAQ2.1"));
    return;
  }

  if (cmd[0] == '0' && cmd[1] == '\0') {
    stopAndZeroOutputs();
    return;
  }

  if (cmd[0] == 'S' && cmd[1] == ':') {
    const char *comma = strchr(cmd + 2, ',');
    if (comma != nullptr) {
      long pUs = atol(cmd + 2);
      int mask = atoi(comma + 1) & 0x3F;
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
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r' || c == '\n') {
      if (cmdLen > 0) {
        cmdBuf[cmdLen] = '\0';
        handleCommand(cmdBuf);
        cmdLen = 0;
      }
    } else if (cmdLen < (CMD_BUF_SIZE - 1)) {
      cmdBuf[cmdLen++] = c;
    } else {
      // Discard overly long malformed command until newline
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
  pollSerialCommands();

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
