#include "HomeworkMemoryExercise.h"

#include <Arduino.h>
#include <esp_heap_caps.h>
#include <string.h>

namespace
{
constexpr size_t kInternalAllocationSize = 16 * 1024;
constexpr size_t kDmaAllocationSize = 8 * 1024;
constexpr size_t kPsramAllocationSize = 64 * 1024;
constexpr size_t kRepeatedCycleCount = 20;
constexpr size_t kOversizedPsramRequestSize = 5 * 1024 * 1024;
constexpr unsigned long kLabSectionPauseMs = 150;

struct MemorySnapshot
{
    size_t heap_total_size;
    size_t heap_free_size;
    size_t psram_total_size;
    size_t psram_free_size;
    size_t internal_free_size;
    size_t cap_internal_free_size;
    size_t cap_8bit_free_size;
    size_t cap_dma_free_size;
    size_t cap_spiram_free_size;
    size_t largest_internal_block;
    size_t largest_dma_block;
    size_t largest_spiram_block;
};

struct AllocationResult
{
    const char *label;
    size_t size;
    uint32_t capability;
    bool enabled;
    bool success;
    uint8_t *buffer;
};

struct ExperimentConfig
{
    const char *name;
    const char *description;
    bool allocate_internal;
    bool allocate_dma;
    bool allocate_psram;
    size_t internal_size;
    size_t dma_size;
    size_t psram_size;
};

MemorySnapshot captureMemorySnapshot()
{
    return {
        ESP.getHeapSize(),
        ESP.getFreeHeap(),
        ESP.getPsramSize(),
        ESP.getFreePsram(),
        heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
        heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
        heap_caps_get_free_size(MALLOC_CAP_8BIT),
        heap_caps_get_free_size(MALLOC_CAP_DMA),
        heap_caps_get_free_size(MALLOC_CAP_SPIRAM),
        heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL),
        heap_caps_get_largest_free_block(MALLOC_CAP_DMA),
        heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM),
    };
}

const char *capabilityToString(uint32_t capability)
{
    if (capability == MALLOC_CAP_INTERNAL)
    {
        return "MALLOC_CAP_INTERNAL";
    }
    if (capability == MALLOC_CAP_DMA)
    {
        return "MALLOC_CAP_DMA";
    }
    if (capability == MALLOC_CAP_SPIRAM)
    {
        return "MALLOC_CAP_SPIRAM";
    }
    return "UNKNOWN_CAPABILITY";
}

long calculateDelta(size_t before, size_t after)
{
    return static_cast<long>(after) - static_cast<long>(before);
}

void prepareHomeworkAllocator()
{
#ifdef BOARD_HAS_PSRAM
    static bool extmem_enabled = false;
    if (!extmem_enabled)
    {
        heap_caps_malloc_extmem_enable(0);
        extmem_enabled = true;
    }
#endif
}

void printSectionDivider()
{
    Serial.println();
    Serial.println("--------------------------------------------------");
}

void printExperimentHeader(const char *title, const char *description)
{
    printSectionDivider();
    Serial.printf(">>> %s\n", title);
    if (description && description[0] != '\0')
    {
        Serial.println(description);
    }
}

void printMemoryStatus(const char *title, const MemorySnapshot &snapshot)
{
    Serial.println();
    Serial.println(title);
    Serial.printf("Heap total size: %u bytes\n", static_cast<unsigned>(snapshot.heap_total_size));
    Serial.printf("Heap free size: %u bytes\n", static_cast<unsigned>(snapshot.heap_free_size));
    Serial.printf("Internal memory free: %u bytes\n", static_cast<unsigned>(snapshot.internal_free_size));
    Serial.printf("PSRAM total size: %u bytes\n", static_cast<unsigned>(snapshot.psram_total_size));
    Serial.printf("PSRAM free size: %u bytes\n", static_cast<unsigned>(snapshot.psram_free_size));
    Serial.printf("MALLOC_CAP_INTERNAL free: %u bytes\n", static_cast<unsigned>(snapshot.cap_internal_free_size));
    Serial.printf("MALLOC_CAP_8BIT free: %u bytes\n", static_cast<unsigned>(snapshot.cap_8bit_free_size));
    Serial.printf("MALLOC_CAP_DMA free: %u bytes\n", static_cast<unsigned>(snapshot.cap_dma_free_size));
    Serial.printf("MALLOC_CAP_SPIRAM free: %u bytes\n", static_cast<unsigned>(snapshot.cap_spiram_free_size));
    Serial.printf("Largest free block (INTERNAL): %u bytes\n", static_cast<unsigned>(snapshot.largest_internal_block));
    Serial.printf("Largest free block (DMA): %u bytes\n", static_cast<unsigned>(snapshot.largest_dma_block));
    Serial.printf("Largest free block (SPIRAM): %u bytes\n", static_cast<unsigned>(snapshot.largest_spiram_block));
}

void printAllocationResult(const AllocationResult &allocation)
{
    Serial.printf("Allocation request: %s, size=%u bytes, capability=%s -> %s\n",
                  allocation.label,
                  static_cast<unsigned>(allocation.size),
                  capabilityToString(allocation.capability),
                  allocation.enabled ? (allocation.success ? "SUCCESS" : "FAILED") : "SKIPPED");

    if (allocation.enabled && !allocation.success && allocation.capability == MALLOC_CAP_SPIRAM)
    {
        Serial.println("Note: PSRAM allocation failed or PSRAM is unavailable.");
    }
}

void printDeltaSummary(const char *title, const MemorySnapshot &before, const MemorySnapshot &after)
{
    Serial.println();
    Serial.println(title);
    Serial.printf("Heap free delta: %ld bytes\n", calculateDelta(before.heap_free_size, after.heap_free_size));
    Serial.printf("Internal free delta: %ld bytes\n", calculateDelta(before.internal_free_size, after.internal_free_size));
    Serial.printf("DMA free delta: %ld bytes\n", calculateDelta(before.cap_dma_free_size, after.cap_dma_free_size));
    Serial.printf("PSRAM free delta: %ld bytes\n", calculateDelta(before.psram_free_size, after.psram_free_size));
    Serial.printf("Largest internal block delta: %ld bytes\n",
                  calculateDelta(before.largest_internal_block, after.largest_internal_block));
    Serial.printf("Largest DMA block delta: %ld bytes\n",
                  calculateDelta(before.largest_dma_block, after.largest_dma_block));
    Serial.printf("Largest SPIRAM block delta: %ld bytes\n",
                  calculateDelta(before.largest_spiram_block, after.largest_spiram_block));
}

void freeAllocation(AllocationResult &allocation)
{
    if (allocation.buffer != NULL)
    {
        free(allocation.buffer);
        allocation.buffer = NULL;
    }
}

void populateAllocations(const ExperimentConfig &config, AllocationResult (&allocations)[3])
{
    allocations[0] = {"Internal SRAM buffer", config.internal_size, MALLOC_CAP_INTERNAL, config.allocate_internal, false, NULL};
    allocations[1] = {"DMA buffer", config.dma_size, MALLOC_CAP_DMA, config.allocate_dma, false, NULL};
    allocations[2] = {"PSRAM buffer", config.psram_size, MALLOC_CAP_SPIRAM, config.allocate_psram, false, NULL};
}

void runAllocationSequence(AllocationResult (&allocations)[3], unsigned *failure_count = NULL)
{
    for (AllocationResult &allocation : allocations)
    {
        if (allocation.enabled)
        {
            allocation.buffer = static_cast<uint8_t *>(heap_caps_malloc(allocation.size, allocation.capability));
            if (allocation.buffer != NULL)
            {
                memset(allocation.buffer, 0xA5, allocation.size);
                allocation.success = true;
            }
            else if (failure_count != NULL)
            {
                ++(*failure_count);
            }
        }

        printAllocationResult(allocation);
    }
}

void releaseAllocations(AllocationResult (&allocations)[3])
{
    for (AllocationResult &allocation : allocations)
    {
        freeAllocation(allocation);
    }
}

const char *allocationSummaryStatus(const AllocationResult &allocation)
{
    if (!allocation.enabled)
    {
        return "SKIPPED";
    }
    return allocation.success ? "SUCCESS" : "FAILED";
}

void printCompactDeltaLine(const char *label, const MemorySnapshot &before, const MemorySnapshot &after)
{
    Serial.printf("%s: heap=%ld internal=%ld dma=%ld psram=%ld int_block=%ld dma_block=%ld spiram_block=%ld\n",
                  label,
                  calculateDelta(before.heap_free_size, after.heap_free_size),
                  calculateDelta(before.internal_free_size, after.internal_free_size),
                  calculateDelta(before.cap_dma_free_size, after.cap_dma_free_size),
                  calculateDelta(before.psram_free_size, after.psram_free_size),
                  calculateDelta(before.largest_internal_block, after.largest_internal_block),
                  calculateDelta(before.largest_dma_block, after.largest_dma_block),
                  calculateDelta(before.largest_spiram_block, after.largest_spiram_block));
}

void runCompactExperiment(const ExperimentConfig &config)
{
    printSectionDivider();
    Serial.printf(">>> %s\n", config.name);

    AllocationResult allocations[3];
    populateAllocations(config, allocations);

    const MemorySnapshot before = captureMemorySnapshot();
    runAllocationSequence(allocations);
    const MemorySnapshot after_allocation = captureMemorySnapshot();
    releaseAllocations(allocations);
    const MemorySnapshot after_free = captureMemorySnapshot();

    Serial.printf("Requests: int=%u dma=%u psram=%u\n",
                  config.allocate_internal ? static_cast<unsigned>(config.internal_size) : 0U,
                  config.allocate_dma ? static_cast<unsigned>(config.dma_size) : 0U,
                  config.allocate_psram ? static_cast<unsigned>(config.psram_size) : 0U);
    Serial.printf("Results: INT=%s DMA=%s PSRAM=%s\n",
                  allocationSummaryStatus(allocations[0]),
                  allocationSummaryStatus(allocations[1]),
                  allocationSummaryStatus(allocations[2]));
    printCompactDeltaLine("Delta", before, after_allocation);
    printCompactDeltaLine("Recovery", before, after_free);
    Serial.flush();
    delay(kLabSectionPauseMs);
}

void runSingleExperiment(const ExperimentConfig &config)
{
    printExperimentHeader(config.name, config.description);

    AllocationResult allocations[3];
    populateAllocations(config, allocations);

    const MemorySnapshot before = captureMemorySnapshot();
    printMemoryStatus("=== Before Allocation ===", before);

    Serial.println();
    Serial.println("=== Allocation Requests ===");
    runAllocationSequence(allocations);

    const MemorySnapshot after_allocation = captureMemorySnapshot();
    printMemoryStatus("=== After Allocation ===", after_allocation);
    printDeltaSummary("=== Allocation Delta ===", before, after_allocation);

    releaseAllocations(allocations);

    const MemorySnapshot after_free = captureMemorySnapshot();
    printMemoryStatus("=== After Free ===", after_free);
    printDeltaSummary("=== Recovery Delta vs Before ===", before, after_free);
    Serial.flush();
    delay(kLabSectionPauseMs);
}

void runRepeatedExperiment(const ExperimentConfig &config, size_t cycle_count)
{
    printExperimentHeader("Repeated Allocation/Free x20",
                          "Repeat the baseline allocation/free workload to observe recovery stability.");

    const MemorySnapshot before = captureMemorySnapshot();
    printMemoryStatus("=== Before First Cycle ===", before);

    unsigned failure_count = 0;
    for (size_t cycle = 0; cycle < cycle_count; ++cycle)
    {
        AllocationResult allocations[3];
        populateAllocations(config, allocations);
        runAllocationSequence(allocations, &failure_count);
        releaseAllocations(allocations);
    }

    const MemorySnapshot after = captureMemorySnapshot();
    Serial.println();
    Serial.println("=== Repeated Allocation Summary ===");
    Serial.printf("Cycle count: %u\n", static_cast<unsigned>(cycle_count));
    Serial.printf("Total failed allocations: %u\n", failure_count);
    printMemoryStatus("=== After Final Free ===", after);
    printDeltaSummary("=== Repeated Stability Delta ===", before, after);
    Serial.flush();
    delay(kLabSectionPauseMs);
}

void runFailureExperiment()
{
    printExperimentHeader("Failure Case: Oversized PSRAM Request",
                          "Request a PSRAM buffer larger than the available external memory and verify that the program continues.");

    AllocationResult allocations[3] = {
        {"Internal SRAM buffer", kInternalAllocationSize, MALLOC_CAP_INTERNAL, false, NULL},
        {"DMA buffer", kDmaAllocationSize, MALLOC_CAP_DMA, false, NULL},
        {"Oversized PSRAM buffer", kOversizedPsramRequestSize, MALLOC_CAP_SPIRAM, true, NULL},
    };

    const MemorySnapshot before = captureMemorySnapshot();
    printMemoryStatus("=== Before Allocation ===", before);

    Serial.println();
    Serial.println("=== Allocation Requests ===");
    runAllocationSequence(allocations);

    const MemorySnapshot after_allocation = captureMemorySnapshot();
    printMemoryStatus("=== After Allocation ===", after_allocation);
    printDeltaSummary("=== Allocation Delta ===", before, after_allocation);

    releaseAllocations(allocations);

    const MemorySnapshot after_free = captureMemorySnapshot();
    printMemoryStatus("=== After Free ===", after_free);
    printDeltaSummary("=== Recovery Delta vs Before ===", before, after_free);
    Serial.flush();
    delay(kLabSectionPauseMs);
}

void runRepeatedExperimentCompact(const ExperimentConfig &config, size_t cycle_count)
{
    printSectionDivider();
    Serial.println(">>> Repeated Allocation/Free x20");

    const MemorySnapshot before = captureMemorySnapshot();
    unsigned failure_count = 0;
    for (size_t cycle = 0; cycle < cycle_count; ++cycle)
    {
        AllocationResult allocations[3];
        populateAllocations(config, allocations);
        runAllocationSequence(allocations, &failure_count);
        releaseAllocations(allocations);
    }

    const MemorySnapshot after = captureMemorySnapshot();
    Serial.printf("Summary: cycles=%u failures=%u\n",
                  static_cast<unsigned>(cycle_count),
                  failure_count);
    printCompactDeltaLine("Stability", before, after);
    Serial.flush();
    delay(kLabSectionPauseMs);
}

void runFailureExperimentCompact()
{
    printSectionDivider();
    Serial.println(">>> Failure Case: Oversized PSRAM Request");

    AllocationResult allocations[3] = {
        {"Internal SRAM buffer", kInternalAllocationSize, MALLOC_CAP_INTERNAL, false, false, NULL},
        {"DMA buffer", kDmaAllocationSize, MALLOC_CAP_DMA, false, false, NULL},
        {"Oversized PSRAM buffer", kOversizedPsramRequestSize, MALLOC_CAP_SPIRAM, true, false, NULL},
    };

    const MemorySnapshot before = captureMemorySnapshot();
    runAllocationSequence(allocations);
    const MemorySnapshot after_allocation = captureMemorySnapshot();
    releaseAllocations(allocations);
    const MemorySnapshot after_free = captureMemorySnapshot();

    Serial.printf("Request: psram=%u\n", static_cast<unsigned>(kOversizedPsramRequestSize));
    Serial.printf("Result: INT=%s DMA=%s PSRAM=%s\n",
                  allocationSummaryStatus(allocations[0]),
                  allocationSummaryStatus(allocations[1]),
                  allocationSummaryStatus(allocations[2]));
    printCompactDeltaLine("Delta", before, after_allocation);
    printCompactDeltaLine("Recovery", before, after_free);
    Serial.flush();
    delay(kLabSectionPauseMs);
}
} // namespace

void runHomeworkMemoryExercise()
{
    prepareHomeworkAllocator();
    Serial.println("ESP32 Memory Exercise Homework Mode");

    const ExperimentConfig baseline = {
        "Baseline All Allocations",
        "Allocate 16 KB Internal SRAM, 8 KB DMA memory, and 64 KB PSRAM in one run.",
        true,
        true,
        true,
        kInternalAllocationSize,
        kDmaAllocationSize,
        kPsramAllocationSize,
    };

    runSingleExperiment(baseline);
}

void runHomeworkMemoryLab()
{
    prepareHomeworkAllocator();
    Serial.println("ESP32 Memory Exercise Homework Lab Mode");

    const ExperimentConfig baseline = {
        "Baseline All Allocations",
        "Allocate Internal SRAM, DMA memory, and PSRAM together to reproduce the main assignment scenario.",
        true,
        true,
        true,
        kInternalAllocationSize,
        kDmaAllocationSize,
        kPsramAllocationSize,
    };

    const ExperimentConfig internal_only = {
        "Internal Only",
        "Only request the 16 KB internal SRAM buffer to isolate internal-memory impact.",
        true,
        false,
        false,
        kInternalAllocationSize,
        kDmaAllocationSize,
        kPsramAllocationSize,
    };

    const ExperimentConfig dma_only = {
        "DMA Only",
        "Only request the 8 KB DMA-capable buffer to observe how DMA allocations still consume internal memory.",
        false,
        true,
        false,
        kInternalAllocationSize,
        kDmaAllocationSize,
        kPsramAllocationSize,
    };

    const ExperimentConfig psram_only = {
        "PSRAM Only",
        "Only request the 64 KB PSRAM buffer to isolate external-memory behaviour.",
        false,
        false,
        true,
        kInternalAllocationSize,
        kDmaAllocationSize,
        kPsramAllocationSize,
    };

    Serial.println("Compact summary mode enabled to keep UART logs stable.");
    runCompactExperiment(baseline);
    runCompactExperiment(internal_only);
    runCompactExperiment(dma_only);
    runCompactExperiment(psram_only);
    runRepeatedExperimentCompact(baseline, kRepeatedCycleCount);
    runFailureExperimentCompact();

    printSectionDivider();
    Serial.println("Homework lab experiments completed.");
    Serial.flush();
}
