// Native test adapter. Time advances only at the test's request and during ADC scans.
#include <cstdint>
#include <cstring>
#include <string>
#include <algorithm>
#define NUM_DIGITAL_PINS 20
#ifndef NUM_ANALOG_INPUTS
#define NUM_ANALOG_INPUTS 6
#endif
#ifdef ARDUINO_AVR_LEONARDO
static int analogPinToChannel(int pin) {
  const int mux[] = {7,6,5,4,1,0,8,10,11,12,13,9};
  return mux[pin];
}
#endif
enum {A0,A1,A2,A3,A4,A5,OUTPUT,LOW=0};
#define F(x) x
#define highByte(x) ((x)>>8)
#define lowByte(x) ((x)&255)
#define constrain(x,a,b) std::min(b,std::max(a,x))
static uint32_t tick;
static int pins[NUM_DIGITAL_PINS];
uint32_t micros(){return tick;}
void pinMode(int,int){}
void digitalWrite(int pin,int value){pins[pin]=value;}
void analogWrite(int pin,int value){pins[pin]=value;}
int analogRead(int channel){tick+=56; return 1023-channel;}
struct Port {
  std::string rx,tx;
  void begin(int){}
  void setTimeout(int){}
  int available(){return rx.size();}
  int availableForWrite(){return 63;}
  char read(){char c=rx.front(); rx.erase(0,1); return c;}
  void print(const char *s){tx+=s;}
  void print(char c){tx+=c;}
  void print(int i){tx+=std::to_string(i);}
  void println(int i){print(i);tx+='\n';}
  void print(uint32_t i){tx+=std::to_string(i);}
  void println(const char *s){print(s);tx+='\n';}
  void write(uint8_t *p,int n){tx.append((char*)p,n);}
} Serial;
void loop();
extern "C" int step(uint32_t dt,const char *cmd,char *out,int length){
  tick+=dt;
  Serial.rx.append(cmd,length);
  loop();
  int n=Serial.tx.size();
  if(n>4096) std::abort();
  memcpy(out,Serial.tx.data(),n);
  Serial.tx.clear();
  return n;
}
extern "C" int pin(int i){return pins[i];}
extern "C" uint32_t now(){return tick;}
