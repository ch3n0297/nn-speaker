#include <Arduino.h>

#include "HomeworkMemoryExercise.h"

#if defined(HOMEWORK_MEMORY_EXERCISE) || defined(HOMEWORK_MEMORY_LAB)
namespace
{
#ifdef HOMEWORK_MEMORY_LAB
constexpr unsigned long kHomeworkSerialBaud = 57600;
#else
constexpr unsigned long kHomeworkSerialBaud = 115200;
#endif
} // namespace

void setup()
{
    Serial.begin(kHomeworkSerialBaud);
    delay(1500);
    Serial.println();
    Serial.println("Starting homework build...");

#ifdef HOMEWORK_MEMORY_LAB
    Serial.println("Running lab experiment suite...");
    runHomeworkMemoryLab();
#else
    runHomeworkMemoryExercise();
#endif
}

void loop()
{
    delay(1000);
}
#endif
