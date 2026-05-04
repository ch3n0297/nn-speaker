#include "NeuralNetwork.h"
#include "model.h"
#include "tensorflow/lite/micro/all_ops_resolver.h"
#include "tensorflow/lite/micro/micro_error_reporter.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/schema/schema_generated.h"
#include "tensorflow/lite/version.h"
#include <esp_heap_caps.h>

// approximate working size of our model
const int kArenaSize = 52000;

NeuralNetwork::NeuralNetwork()
{
    m_error_reporter = new tflite::MicroErrorReporter();
    m_model = nullptr;
    m_interpreter = nullptr;
    m_resolver = nullptr;
    input = nullptr;
    output = nullptr;
    m_tensor_arena = nullptr;
    m_tensor_arena_alloc = nullptr;

    m_tensor_arena_alloc = (uint8_t *)heap_caps_malloc(kArenaSize + 16, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (m_tensor_arena_alloc)
    {
        TF_LITE_REPORT_ERROR(m_error_reporter, "Allocated tensor arena in PSRAM");
    }
    else
    {
        m_tensor_arena_alloc = (uint8_t *)heap_caps_malloc(kArenaSize + 16, MALLOC_CAP_8BIT);
        if (m_tensor_arena_alloc)
        {
            TF_LITE_REPORT_ERROR(m_error_reporter, "Allocated tensor arena in internal heap");
        }
    }
    if (!m_tensor_arena_alloc)
    {
        TF_LITE_REPORT_ERROR(m_error_reporter,
                             "Could not allocate arena %d bytes; largest internal=%d, largest psram=%d",
                             kArenaSize + 16,
                             heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                             heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
        return;
    }
    uintptr_t arena_address = reinterpret_cast<uintptr_t>(m_tensor_arena_alloc);
    arena_address = (arena_address + 15) & ~static_cast<uintptr_t>(15);
    m_tensor_arena = reinterpret_cast<uint8_t *>(arena_address);
    TF_LITE_REPORT_ERROR(m_error_reporter, "Loading model");

    m_model = tflite::GetModel(converted_model_tflite);
    if (m_model->version() != TFLITE_SCHEMA_VERSION)
    {
        TF_LITE_REPORT_ERROR(m_error_reporter, "Model provided is schema version %d not equal to supported version %d.",
                             m_model->version(), TFLITE_SCHEMA_VERSION);
        return;
    }
    // This pulls in the operators implementations we need
    m_resolver = new tflite::MicroMutableOpResolver<10>();
    m_resolver->AddConv2D();
    m_resolver->AddMaxPool2D();
    m_resolver->AddFullyConnected();
    m_resolver->AddMul();
    m_resolver->AddAdd();
    m_resolver->AddLogistic();
    m_resolver->AddReshape();
    m_resolver->AddQuantize();
    m_resolver->AddDequantize();

    // Build an interpreter to run the model with.
    m_interpreter = new tflite::MicroInterpreter(
        m_model, *m_resolver, m_tensor_arena, kArenaSize, m_error_reporter);

    // Allocate memory from the tensor_arena for the model's tensors.
    TfLiteStatus allocate_status = m_interpreter->AllocateTensors();
    if (allocate_status != kTfLiteOk)
    {
        TF_LITE_REPORT_ERROR(m_error_reporter, "AllocateTensors() failed");
        return;
    }

    size_t used_bytes = m_interpreter->arena_used_bytes();
    TF_LITE_REPORT_ERROR(m_error_reporter, "Used bytes %d\n", used_bytes);

    // Obtain pointers to the model's input and output tensors.
    input = m_interpreter->input(0);
    output = m_interpreter->output(0);
}

NeuralNetwork::~NeuralNetwork()
{
    delete m_interpreter;
    delete m_resolver;
    heap_caps_free(m_tensor_arena_alloc);
    delete m_error_reporter;
}

bool NeuralNetwork::isReady() const
{
    return m_interpreter && input && output;
}

float *NeuralNetwork::getInputBuffer()
{
    if (!input)
    {
        return nullptr;
    }
    return input->data.f;
}

float NeuralNetwork::predict()
{
    if (!m_interpreter || !output)
    {
        return 0.0f;
    }
    m_interpreter->Invoke();
    return output->data.f[0];
}
