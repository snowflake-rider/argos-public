#include "tailscale.h"
#include <stdio.h>

/* Exercises the actual Go/C archive without enrolling another tailnet node. */
int main(void)
{
    tailscale node = tailscale_new();
    if (node < 0) return 1;
    int configured = tailscale_set_hostname(node, "argos-library-test");
    int closed = tailscale_close(node);
    if (configured != 0 || closed != 0) return 1;
    puts("libtailscale C ABI: create/configure/close passed (no network started).");
    return 0;
}
