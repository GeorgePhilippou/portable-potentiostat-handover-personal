#ifndef EC_RTIA_H
#define EC_RTIA_H
#include "ad5940_lib/ad5940.h"
#include "support/support_functions.h"

/* Each independently importable CCS project includes this same table. */
static const struct { uint32_t ohms; uint8_t selector; } ec_ranges[] = {
    {1000UL, LPTIARTIA_1K},
    {2000UL, LPTIARTIA_2K},
    {3000UL, LPTIARTIA_3K},
    {4000UL, LPTIARTIA_4K},
    {6000UL, LPTIARTIA_6K},
    {8000UL, LPTIARTIA_8K},
    {10000UL, LPTIARTIA_10K},
    {12000UL, LPTIARTIA_12K},
    {16000UL, LPTIARTIA_16K},
    {20000UL, LPTIARTIA_20K},
    {24000UL, LPTIARTIA_24K},
    {30000UL, LPTIARTIA_30K},
    {32000UL, LPTIARTIA_32K},
    {40000UL, LPTIARTIA_40K},
    {48000UL, LPTIARTIA_48K},
    {64000UL, LPTIARTIA_64K},
    {85000UL, LPTIARTIA_85K},
    {96000UL, LPTIARTIA_96K},
    {100000UL, LPTIARTIA_100K},
};
#define EC_RANGE_COUNT (sizeof ec_ranges / sizeof ec_ranges[0])

static uint32_t ec_rtia_selector(int32_t ohms)
{
    uint8_t i;
    for (i = 0; i < EC_RANGE_COUNT; ++i)
        if ((int32_t)ec_ranges[i].ohms == ohms)
            return ec_ranges[i].selector;
    return LPTIARTIA_OPEN; /* Invalid input, never applied. */
}

static void ec_rtia_options(const char *prefix)
{
    uint8_t i;
    writeStringUART(prefix);
    writeStringUART("RTIA_OPTIONS_OHM,");
    for (i = 0; i < EC_RANGE_COUNT; ++i)
    {
        if (i) writeChar(',');
        writeUIntUART(ec_ranges[i].ohms);
    }
    writeNewLine();
}

static void ec_rtia_report(const char *prefix, uint32_t selector, float calibrated)
{
    uint8_t i;
    for (i = 0; i < EC_RANGE_COUNT; ++i)
        if (ec_ranges[i].selector == selector)
        {
            writeStringUART(prefix);
            writeStringUART("RTIA_NOMINAL_OHM,");
            writeUIntUART(ec_ranges[i].ohms);
            writeNewLine();
            break;
        }
    writeStringUART(prefix);
    writeStringUART("RTIA_CALIBRATED_OHM,");
    writeFloatUART(calibrated);
}
#endif
