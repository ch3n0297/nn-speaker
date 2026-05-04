#include <Arduino.h>
#include "I2SSampler.h"
#include "AudioProcessor.h"
#include "NeuralNetwork.h"
#include "RingBuffer.h"
#include "DetectWakeWordState.h"
#include "../IndicatorLight.h"
#include "../config.h"

#define WINDOW_SIZE 320
#define STEP_SIZE 160
#define POOLING_SIZE 6
#define AUDIO_LENGTH 16000
#define REQUIRED_CONSECUTIVE_WAKE_DETECTIONS 2
#define WAKE_DETECTION_COOLDOWN_MS 1200
#define MIN_WAKE_AUDIO_AVG_ABS 100.0f

DetectWakeWordState::DetectWakeWordState(I2SSampler *sample_provider, IndicatorLight *indicator_light)
{
    // save the sample provider for use later
    m_sample_provider = sample_provider;
    m_indicator_light = indicator_light;
    // some stats on performance
    m_average_detect_time = 0;
    m_number_of_runs = 0;
    m_ignore_audio_until_ms = 0;
    m_nn = NULL;
    m_audio_processor = NULL;
}
void DetectWakeWordState::enterState()
{
    // Create our neural network
    m_nn = new NeuralNetwork();
    if (!m_nn || !m_nn->isReady())
    {
        Serial.println("Wake neural net is not ready");
    }
    else
    {
        Serial.println("Created Neural Net");
    }
    // create our audio processor
    m_audio_processor = new AudioProcessor(AUDIO_LENGTH, WINDOW_SIZE, STEP_SIZE, POOLING_SIZE);
    Serial.println("Created audio processor");

    m_number_of_detections = 0;
    m_ignore_audio_until_ms = millis() + WAKE_DETECTION_COOLDOWN_MS;
    Serial.printf("Wake detector armed; ignoring audio for %dms\n", WAKE_DETECTION_COOLDOWN_MS);
}
bool DetectWakeWordState::run()
{
    if (millis() < m_ignore_audio_until_ms)
    {
        return false;
    }
    if (!m_nn || !m_nn->isReady() || !m_audio_processor)
    {
        if (m_number_of_runs % 20 == 0)
        {
            Serial.println("Wake detector unavailable; model or audio processor is not ready");
        }
        m_number_of_runs++;
        return false;
    }

    // time how long this takes for stats
    long start = millis();
    // get access to the samples that have been read in
    RingBufferAccessor *reader = m_sample_provider->getRingBufferReader();
    // rewind by 1 second
    reader->rewind(16000);
    long sample_sum_abs = 0;
    int16_t sample_min = 32767;
    int16_t sample_max = -32768;
    for (int i = 0; i < AUDIO_LENGTH; i++)
    {
        int16_t sample = reader->getCurrentSample();
        if (sample < sample_min)
        {
            sample_min = sample;
        }
        if (sample > sample_max)
        {
            sample_max = sample;
        }
        sample_sum_abs += abs(sample);
        reader->moveToNextSample();
    }
    reader->rewind(AUDIO_LENGTH);
    float sample_mean_abs = sample_sum_abs / float(AUDIO_LENGTH);
    if (sample_mean_abs < MIN_WAKE_AUDIO_AVG_ABS)
    {
        if (m_number_of_runs % 20 == 0)
        {
            Serial.printf("Wake audio too quiet: min=%d max=%d avg_abs=%.1f min_required=%.1f\n",
                          sample_min,
                          sample_max,
                          sample_mean_abs,
                          MIN_WAKE_AUDIO_AVG_ABS);
        }
        m_number_of_detections = 0;
        delete reader;
        m_number_of_runs++;
        return false;
    }
    // get hold of the input buffer for the neural network so we can feed it data
    float *input_buffer = m_nn->getInputBuffer();
    if (!input_buffer)
    {
        Serial.println("Wake word model input buffer unavailable");
        delete reader;
        return false;
    }
    // process the samples to get the spectrogram
    m_audio_processor->get_spectrogram(reader, input_buffer);
    // finished with the sample reader
    delete reader;
    float spectrogram_mean_abs = 0.0f;
    for (int i = 0; i < 99 * 43; i++)
    {
        spectrogram_mean_abs += fabsf(input_buffer[i]);
    }
    spectrogram_mean_abs /= (99.0f * 43.0f);
    // get the prediction for the spectrogram
    float output = m_nn->predict();
    long end = millis();
    // compute the stats
    m_average_detect_time = (end - start) * 0.1 + m_average_detect_time * 0.9;
    m_number_of_runs++;
    // log out some timing info
    if (m_number_of_runs == 100)
    {
        m_number_of_runs = 0;
        Serial.printf("Average detection time %.fms\n", m_average_detect_time);
    }
    else if (m_number_of_runs % 20 == 0)
    {
        Serial.printf("Audio stats min=%d max=%d avg_abs=%.1f spec_abs=%.3f\n",
                      sample_min, sample_max, sample_mean_abs, spectrogram_mean_abs);
        Serial.printf("Wake score %.2f (threshold %.2f)\n", output, WAKE_WORD_THRESHOLD);
    }
    // use quite a high threshold to prevent false positives
    if (output > WAKE_WORD_THRESHOLD)
    {
        m_number_of_detections++;
        Serial.printf("Wake candidate %d/%d: score=%.2f threshold=%.2f min=%d max=%d avg_abs=%.1f spec_abs=%.3f\n",
                      m_number_of_detections,
                      REQUIRED_CONSECUTIVE_WAKE_DETECTIONS,
                      output,
                      WAKE_WORD_THRESHOLD,
                      sample_min,
                      sample_max,
                      sample_mean_abs,
                      spectrogram_mean_abs);
        if (m_number_of_detections >= REQUIRED_CONSECUTIVE_WAKE_DETECTIONS)
        {
            m_number_of_detections = 0;
            m_indicator_light->setState(ON);
            // detected the wake word in several runs, move to the next state
            Serial.printf("Wake word '%s' detected (P=%.2f)\n", WAKE_WORD_NAME, output);
            return true;
        }
    }
    else if (m_number_of_detections > 0)
    {
        Serial.printf("Wake candidate reset: score %.2f below threshold %.2f\n", output, WAKE_WORD_THRESHOLD);
        m_number_of_detections = 0;
    }
    // nothing detected stay in the current state
    return false;
}
void DetectWakeWordState::exitState()
{
    // Create our neural network
    delete m_nn;
    m_nn = NULL;
    delete m_audio_processor;
    m_audio_processor = NULL;
    uint32_t free_ram = esp_get_free_heap_size();
    Serial.printf("Free ram after DetectWakeWord cleanup %d\n", free_ram);
}
