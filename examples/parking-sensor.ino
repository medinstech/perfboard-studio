// Parking sensor: the nearer something is, the more lights come on and the faster it beeps.
// For the board in parking-sensor.perf. Load it in the Simulate window, or upload it to the Nano.

const int GREEN = 3;
const int YELLOW = 4;
const int RED = 5;
const int BUZZER = 6;
const int TRIG = 9;
const int ECHO = 10;

void setup() {
  pinMode(GREEN, OUTPUT);
  pinMode(YELLOW, OUTPUT);
  pinMode(RED, OUTPUT);
  pinMode(BUZZER, OUTPUT);
  pinMode(TRIG, OUTPUT);
  pinMode(ECHO, INPUT);
}

// How far away it is, in centimetres. Sound takes 58 microseconds there and back for each one.
int distance() {
  digitalWrite(TRIG, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG, LOW);
  unsigned long echo = pulseIn(ECHO, HIGH, 30000);
  return echo == 0 ? 999 : echo / 58;
}

void loop() {
  int cm = distance();

  digitalWrite(GREEN, cm < 150);
  digitalWrite(YELLOW, cm < 80);
  digitalWrite(RED, cm < 30);

  if (cm < 150) digitalWrite(BUZZER, HIGH);
  delay(60);
  if (cm >= 15) digitalWrite(BUZZER, LOW);  // nearer than that it does not stop
  delay(cm < 150 ? 20 + cm * 4 : 100);
}
