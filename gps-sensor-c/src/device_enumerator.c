/**
 * @file device_enumerator.c
 * @brief 디렉터리를 열어 하위 경로를 출력하고 실제 하위 디렉터리로 내려간다.
 *
 * 재귀 호출은 함수가 자기 자신을 다시 부르는 것이다. 하위 폴더를 만날 때
 * 같은 탐색을 반복하되, .과 ..은 건너뛰어 현재·부모 폴더로 되돌아가지 않는다.
 * 심볼릭 링크는 표시만 하고 따라가지 않아서 링크를 통한 순환 탐색을 피한다.
 */
#include "device_enumerator.h"
#include <dirent.h> // 디렉터리 탐색 타입과 함수 선언.
#include <stdio.h>  // 출력과 오류 표시 함수.
#include <stdlib.h> // 메모리 할당과 종료 상태 상수.
#include <string.h> // 문자열 비교와 길이 계산.
#include <errno.h>
#include <sys/stat.h>

/**
 * @brief 항목 이름을 부모 경로와 합쳐 출력하고 디렉터리이면 다시 탐색한다.
 * @note readdir가 주는 이름에는 부모 경로가 없다. 매 항목의 전체 경로를 별도로
 * 할당하고, 하위 탐색까지 끝낸 다음 free한다.
 */
int list_devices(const char *starting_dir)
{
    if (starting_dir == NULL || starting_dir[0] == '\0')
    {
        fprintf(stderr, "Starting directory must not be empty\n");
        return EXIT_FAILURE;
    }

    // DIR은 디렉터리 읽기 상태를 보관한다. opendir로 열고 closedir로 닫는다.
    DIR *dir = opendir(starting_dir);
    if (dir == NULL)
    {
        fprintf(stderr, "Cannot open %s: %s\n", starting_dir, strerror(errno));
        return EXIT_FAILURE;
    }

    // dirent는 항목 하나의 정보다. d_name에는 부모 경로를 뺀 이름만 들어 있다.
    struct dirent *entry;
    int result = EXIT_SUCCESS;
    size_t parent_len = strlen(starting_dir);
    const char *separator = starting_dir[parent_len - 1] == '/' ? "" : "/";

    while (1)
    {
        // 하위 탐색도 errno를 바꿀 수 있어 매번 0으로 지운다.
        // readdir가 NULL이면 errno가 0일 때는 끝, 그 외에는 오류다.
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

        // 현재 폴더(.)와 부모 폴더(..)는 다시 탐색하지 않는다.
        if ((strcmp(entry->d_name, ".") == 0) || (strcmp(entry->d_name, "..") == 0))
        {
            continue;
        }
        // 구분자와 문자열 끝까지 들어갈 크기를 할당한다. 하위 탐색이 끝날 때까지 유지한다.
        size_t size = parent_len + strlen(entry->d_name) + 2;
        char *child_path = malloc(size);
        if (child_path == NULL)
        {
            perror("malloc");
            result = EXIT_FAILURE;
            break;
        }
        snprintf(child_path, size, "%s%s%s", starting_dir, separator, entry->d_name);

        // lstat는 링크 대상 대신 링크 자체를 검사한다. 따라서 링크를 따라 내려가지 않는다.
        struct stat info;

        if (lstat(child_path, &info) == -1)
        {
            perror(child_path);
            result = EXIT_FAILURE;
        }
        else
        {
            // 빈 폴더와 심볼릭 링크도 경로를 출력한다.
            printf("%s\n", child_path);
            if (S_ISDIR(info.st_mode) && list_devices(child_path) != EXIT_SUCCESS)
            {
                // 다른 항목은 계속 보되 실패했다는 결과는 유지한다.
                result = EXIT_FAILURE;
            }
        }
        free(child_path);
    }
    // 디렉터리 읽기 상태와 운영체제의 파일 핸들을 해제한다.
    if (closedir(dir) == -1)
    {
        perror(starting_dir);
        result = EXIT_FAILURE;
    }
    return result;
}
