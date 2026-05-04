#include <Arduino.h>
#include <ArduinoJson.h>
#include <WiFi.h>
#include "I2SSampler.h"
#include "RingBuffer.h"
#include "RecogniseCommandState.h"
#include "IndicatorLight.h"
#include "Speaker.h"
#include "IntentProcessor.h"
#include "WitAiChunkedUploader.h"
#include "../config.h"
#include <algorithm>
#include <string.h>

#define WINDOW_SIZE 320
#define STEP_SIZE 160
#define POOLING_SIZE 6
#define AUDIO_LENGTH 16000
#define DEMO_LED_HOLD_AFTER_RECOGNITION_MS 5000

RecogniseCommandState::RecogniseCommandState(I2SSampler *sample_provider, IndicatorLight *indicator_light, Speaker *speaker, IntentProcessor *intent_processor)
{
    // save the sample provider for use later
    m_sample_provider = sample_provider;
    m_indicator_light = indicator_light;
    m_speaker = speaker;
    m_intent_processor = intent_processor;
    m_speech_recogniser = NULL;
    m_connection_ready = false;
    m_recording_sample_count = 0;
    m_recording_sample_min = 0;
    m_recording_sample_max = 0;
    m_recording_sample_sum_abs = 0;
}
void RecogniseCommandState::enterState()
{
    // stash the start time - we will limit ourselves to 5 seconds of data
    m_start_time = millis();
    m_elapsed_time = 0;
    m_last_audio_position = -1;
    m_connection_ready = false;
    m_recording_sample_count = 0;
    m_recording_sample_min = 32767;
    m_recording_sample_max = -32768;
    m_recording_sample_sum_abs = 0;

    uint32_t free_ram = esp_get_free_heap_size();
    Serial.printf("Free ram before connection %d\n", free_ram);

    if (WiFi.status() != WL_CONNECTED)
    {
        Serial.println("Wake detected, but WiFi is not connected; skipping ready ping and command recognition");
        return;
    }

    m_speech_recogniser = new WitAiChunkedUploader(COMMAND_RECOGNITION_ACCESS_KEY);
    if (!m_speech_recogniser || !m_speech_recogniser->connected())
    {
        Serial.println("Wake detected, but Wit.ai connection failed; skipping ready ping");
        delete m_speech_recogniser;
        m_speech_recogniser = NULL;
        return;
    }

    m_connection_ready = true;
    // indicate that we are now recording audio
    m_indicator_light->setState(ON);
    Serial.println("Wake confirmed; playing ready ping and recording command");
    m_speaker->playReady();
    Serial.println("Ready for action");

    free_ram = esp_get_free_heap_size();
    Serial.printf("Free ram after connection %d\n", free_ram);
}
bool RecogniseCommandState::run()
{
    if (!m_connection_ready)
    {
        return true;
    }
    if (!m_speech_recogniser || !m_speech_recogniser->connected())
    {
        // no http client - something went wrong somewhere move to the next state as there's nothing for us to do
        Serial.println("Error - Attempt to run with no http client");
        return true;
    }
    if (m_last_audio_position == -1)
    {
        // set to 1 seconds in the past the allow for the really slow connection time
        m_last_audio_position = m_sample_provider->getCurrentWritePosition() - 16000;
    }
    // how many samples have been captured since we last ran
    int audio_position = m_sample_provider->getCurrentWritePosition();
    // work out how many samples there are taking into account that we can wrap around
    int sample_count = (audio_position - m_last_audio_position + m_sample_provider->getRingBufferSize()) % m_sample_provider->getRingBufferSize();
    // Serial.printf("Last sample position %d, current position %d, number samples %d\n", m_last_audio_position, audio_position, sample_count);
    if (sample_count > 0)
    {
        int pending_sample_count = sample_count;
        // send the samples to the server
        m_speech_recogniser->startChunk(sample_count * sizeof(int16_t));
        RingBufferAccessor *reader = m_sample_provider->getRingBufferReader();
        reader->setIndex(m_last_audio_position);
        // send the samples up in chunks
        int16_t sample_buffer[500];
        while (sample_count > 0)
        {
            int samples_to_send = std::min(sample_count, 500);
            for (int i = 0; i < samples_to_send; i++)
            {
                sample_buffer[i] = reader->getCurrentSample();
                m_recording_sample_min = std::min(m_recording_sample_min, sample_buffer[i]);
                m_recording_sample_max = std::max(m_recording_sample_max, sample_buffer[i]);
                m_recording_sample_sum_abs += abs(sample_buffer[i]);
                reader->moveToNextSample();
            }
            m_speech_recogniser->sendChunkData((const uint8_t *)sample_buffer, samples_to_send * sizeof(int16_t));
            m_recording_sample_count += samples_to_send;
            sample_count -= samples_to_send;
        }
        m_last_audio_position = reader->getIndex();
        m_speech_recogniser->finishChunk();
        delete (reader);

        // has 3 seconds passed?
        unsigned long current_time = millis();
        m_elapsed_time += current_time - m_start_time;
        m_start_time = current_time;
        if (m_elapsed_time > 3000)
        {
            // all done, move to next state
            Serial.println("3 seconds has elapsed - finishing recognition request");
            float recording_mean_abs = m_recording_sample_count > 0
                                           ? m_recording_sample_sum_abs / float(m_recording_sample_count)
                                           : 0.0f;
            Serial.printf("Command recording stats: samples=%d bytes=%d min=%d max=%d avg_abs=%.1f last_chunk_samples=%d\n",
                          m_recording_sample_count,
                          m_recording_sample_count * sizeof(int16_t),
                          m_recording_sample_min,
                          m_recording_sample_max,
                          recording_mean_abs,
                          pending_sample_count);
            // final new line to finish off the request
            Intent intent = m_speech_recogniser->getResults();
            IntentResult intentResult = m_intent_processor->processIntent(intent);
            switch (intentResult)
            {
            case SUCCESS:
                m_speaker->playOK();
                break;
            case FAILED:
                m_speaker->playCantDo();
                break;
            case SILENT_SUCCESS:
                // nothing to do
                break;
            }
            return true;
        }
    }
    // still work to do, stay in this state
    return false;
}

void RecogniseCommandState::exitState()
{
    if (m_connection_ready && DEMO_LED_HOLD_AFTER_RECOGNITION_MS > 0)
    {
        Serial.printf("Holding LED on for demo: %dms\n", DEMO_LED_HOLD_AFTER_RECOGNITION_MS);
        vTaskDelay(pdMS_TO_TICKS(DEMO_LED_HOLD_AFTER_RECOGNITION_MS));
    }
    // Always leave recognition with the LED off, even on early failure paths.
    m_indicator_light->setState(OFF);
    // clean up the speech recognizer client as it takes up a lot of RAM
    delete m_speech_recogniser;
    m_speech_recogniser = NULL;
    m_connection_ready = false;
    uint32_t free_ram = esp_get_free_heap_size();
    Serial.printf("Free ram after request %d\n", free_ram);
}
