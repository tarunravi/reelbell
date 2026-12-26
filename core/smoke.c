#include "cuehouse.h"
#include <assert.h>

int main(void) {
    assert(cuehouse_abi() == 1);
    uint64_t fast = cuehouse_source_key(1, 0, 0, 1, 1, 8);
    assert(fast < cuehouse_source_key(1, 0, 0, 1, 1, 100));
    assert(fast < cuehouse_source_key(1, 0, 0, 0, 1, 1));
    assert(cuehouse_playable(fast));
    assert(!cuehouse_playable(cuehouse_source_key(1, 1, 0, 1, 1, 2)));
    assert(!cuehouse_playable(cuehouse_source_key(0, 0, 0, 1, 1, 0)));
    assert(cuehouse_release_key(1080, 0, 0) < cuehouse_release_key(720, 1, 900));
    assert(cuehouse_progress(9.25, 10, 1) == 2);
    assert(cuehouse_resume(7.125, 10, 0) == 7.125);
    assert(cuehouse_resume(10, 10, 1) == 0);
    assert(!blood_last_trap_code());
    return 0;
}
