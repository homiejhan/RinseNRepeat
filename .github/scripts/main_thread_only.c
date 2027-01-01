/* Makes macOS as strict about the keyboard layout as it can be.
 *
 * macOS only allows these calls on the main thread, but doesn't always check:
 * RinseNRepeat 1.1.1 passed every test on GitHub's Macs, and crashed as it
 * opened on macOS 26.5.1. Loaded into the app with DYLD_INSERT_LIBRARIES, this
 * always checks, and ends the app the way macOS does.
 *
 *     clang -dynamiclib -framework Carbon -o main_thread_only.dylib main_thread_only.c
 */
#include <Carbon/Carbon.h>
#include <dispatch/dispatch.h>

#define REPLACE(name) \
    __attribute__((used, section("__DATA,__interpose"))) static const struct { \
        const void *ours, *theirs; \
    } replace_##name = {(const void *)strict_##name, (const void *)name}

static void *strict_TISGetInputSourceProperty(TISInputSourceRef source, CFStringRef key) {
    dispatch_assert_queue(dispatch_get_main_queue());
    return TISGetInputSourceProperty(source, key);
}
REPLACE(TISGetInputSourceProperty);

static TISInputSourceRef strict_TISCopyCurrentKeyboardInputSource(void) {
    dispatch_assert_queue(dispatch_get_main_queue());
    return TISCopyCurrentKeyboardInputSource();
}
REPLACE(TISCopyCurrentKeyboardInputSource);

static TISInputSourceRef strict_TISCopyCurrentASCIICapableKeyboardLayoutInputSource(void) {
    dispatch_assert_queue(dispatch_get_main_queue());
    return TISCopyCurrentASCIICapableKeyboardLayoutInputSource();
}
REPLACE(TISCopyCurrentASCIICapableKeyboardLayoutInputSource);
