/* Read little-endian SC16 IQ and print frames from the Nuand decoder. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "adsb.h"

int main(void)
{
    c16_t sample;
    size_t count;
    init(0, 0);
    while ((count = fread(&sample, 1, sizeof sample, stdin)) == sizeof sample) {
        message_t *message = rx(&sample);
        if (message == NULL)
            continue;
        for (size_t i = 0; i < message->msg_size; ++i)
            printf("%02X", (unsigned int)message->data[i]);
        putchar('\n');
        free(message->data);
        free(message);
    }
    return count != 0 || ferror(stdin) || fflush(stdout) == EOF;
}
