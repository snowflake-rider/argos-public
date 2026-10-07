#include "device_enumerator.h"
#include <dirent.h> // Declares DIR, struct dirent, opendir(), readdir(), and closedir().
#include <stdio.h>  // Declares printf() and perror().
#include <stdlib.h> // Defines EXIT_SUCCESS and EXIT_FAILURE.
#include <string.h> // Declares strcmp() for comparing string contents.
#include <errno.h>
#include <sys/stat.h>

int list_devices(const char *starting_dir)
{
    if (starting_dir == NULL || starting_dir[0] == '\0')
    {
        fprintf(stderr, "Starting directory must not be empty\n");
        return EXIT_FAILURE;
    }

    // DIR: directory stream
    // opendir: open a directory stream
    DIR *dir = opendir(starting_dir);
    if (dir == NULL)
    {
        fprintf(stderr, "Cannot open %s: %s\n", starting_dir, strerror(errno));
        return EXIT_FAILURE;
    }

    // dirent: directory entry
    // d_name: entry name, without its parent path
    struct dirent *entry;
    int result = EXIT_SUCCESS;
    size_t parent_len = strlen(starting_dir);
    const char *separator = starting_dir[parent_len - 1] == '/' ? "" : "/";

    while (1)
    {
        // Reset errno before each read: recursive calls can also change it.
        // NULL with errno == 0 means end of directory; otherwise it is an error.
        errno = 0;
        entry = readdir(dir);
        if (entry == NULL)
        {
            if (errno != 0)
            {
                perror(starting_dir);
                result = EXIT_FAILURE;
            }
            break;
        }

        // "." : curr dir , ".." : parent dir
        // skip curr dir or parent dir
        if ((strcmp(entry->d_name, ".") == 0) || (strcmp(entry->d_name, "..") == 0))
        {
            continue;
        }
        // Allocate a full child path, allowing room for '/' and the final '\0'.
        // Keep it alive until the recursive call has finished using it.
        size_t size = parent_len + strlen(entry->d_name) + 2;
        char *child_path = malloc(size);
        if (child_path == NULL)
        {
            perror("malloc");
            result = EXIT_FAILURE;
            break;
        }
        snprintf(child_path, size, "%s%s%s", starting_dir, separator, entry->d_name);

        // lstat inspects symlinks themselves, so we do not recurse through them.
        struct stat info;

        if (lstat(child_path, &info) == -1)
        {
            perror(child_path);
            result = EXIT_FAILURE;
        }
        else
        {
            // Print every entry, including empty directories and symbolic links.
            printf("%s\n", child_path);
            if (S_ISDIR(info.st_mode) && list_devices(child_path) != EXIT_SUCCESS)
            {
                // Preserve the failure while continuing with other entries.
                result = EXIT_FAILURE;
            }
        }
        free(child_path);
    }
    // Release the directory stream and its underlying file descriptor.
    if (closedir(dir) == -1)
    {
        perror(starting_dir);
        result = EXIT_FAILURE;
    }
    return result;
}
