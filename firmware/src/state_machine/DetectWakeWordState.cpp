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

DetectWakeWordState::DetectWakeWordState(I2SSampler *sample_provider, IndicatorLight *indicator_light)
{
    // save the sample provider for use later
    m_sample_provider = sample_provider;
    m_indicator_light = indicator_light;
    // some stats on performance
    m_average_detect_time = 0;
    m_number_of_runs = 0;
}
void DetectWakeWordState::enterState()
{
    // Create our neural network
    m_nn = new NeuralNetwork();
    Serial.println("Created Neral Net");
    // create our audio processor
    m_audio_processor = new AudioProcessor(AUDIO_LENGTH, WINDOW_SIZE, STEP_SIZE, POOLING_SIZE);
    Serial.println("Created audio processor");

    m_number_of_detections = 0;
}
bool DetectWakeWordState::run()
{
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
        float sample_mean_abs = sample_sum_abs / float(AUDIO_LENGTH);
        Serial.printf("Audio stats min=%d max=%d avg_abs=%.1f spec_abs=%.3f\n",
                      sample_min, sample_max, sample_mean_abs, spectrogram_mean_abs);
        Serial.printf("Wake score %.2f (threshold %.2f)\n", output, WAKE_WORD_THRESHOLD);
    }
    // use quite a high threshold to prevent false positives
    if (output > WAKE_WORD_THRESHOLD)
    {
        m_number_of_detections++;
        if (m_number_of_detections > 1)
        {
            m_number_of_detections = 0;
            m_indicator_light->setState(ON);
            // detected the wake word in several runs, move to the next state
            Serial.printf("Wake word '%s' detected (P=%.2f)\n", WAKE_WORD_NAME, output);
            return true;
        }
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
