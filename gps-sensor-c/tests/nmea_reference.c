#include "gps_reader.h"
#include "json_writer.h"
#include <stdio.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    gps_data_point points[100];
    size_t count = 0;
    while (count < 100 && read_gps(STDIN_FILENO, &points[count]) == 0) ++count;
    if (!count) return 1;
    return write_gps_json(argv[1], points, count) == 0 ? 0 : 1;
}
