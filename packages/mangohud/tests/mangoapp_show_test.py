"""Check the patched MangoApp main loop with a game that stops presenting."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    source = (Path(sys.argv[1]) / "src/app/main.cpp").read_text()
    start = source.index("        if (!real_params->no_display){", source.index("// Main loop"))
    end = source.index("        } else if (!mangoapp_paused)", start)
    loop = source[start:end]

    # Simulate a timed-out wait and a hide request arriving during the wait.
    harness = r"""
#include <cassert>
#include <chrono>
#include <mutex>
#include <cstdint>
struct Params { bool no_display = false; int control = -1; } params;
struct Wait {
    bool hide = false;
    template<class Lock, class Time, class Predicate>
    bool wait_for(Lock&, Time, Predicate ready) {
        if (!ready() && hide) params.no_display = true;
        return ready();
    }
} mangoapp_cv;
std::mutex mangoapp_m;
bool mangoapp_paused = true, new_frame = false;
struct GPU { void resume() {} };
struct GPUs { GPU* available_gpus[1]; } *gpus = nullptr;
unsigned swaps = 0, announcements = 0, before_show = 0;
#define glfwShowWindow(...) (before_show = swaps)
#define glfwSwapBuffers(...) (++swaps)
#define XChangeProperty(...) do { assert(swaps == before_show + 1); ++announcements; } while (0)
namespace ImGui { void Render() {} }
#define glEnable(...) ((void)0)
#define glBlendFunc(...) ((void)0)
#define glClearColor(...) ((void)0)
#define glClear(...) ((void)0)
#define ImGui_ImplOpenGL3_RenderDrawData(...) ((void)0)
#define XSync(...) ((void)0)
#define control_client_check(...) ((void)0)
#define process_control_socket(...) ((void)0)
#define render(...) false

bool present() {
    auto real_params = &params;
    do {
        // PRODUCTION
            return true;
        }
    } while (false);
    return false;
}

int main() {
    assert(present());                    // unhide over a paused game
    assert(swaps == 1 && announcements == 1);
    assert(!present());                   // no unbounded redraw
    new_frame = true;
    assert(present() && !new_frame);      // game resumes
    assert(!present());
    assert(swaps == 2 && announcements == 1);
    mangoapp_paused = true;
    new_frame = true;
    assert(present() && !new_frame);      // unhide and frame coalesce
    assert(!present());
    mangoapp_cv.hide = true;
    assert(!present() && params.no_display);
    new_frame = true;
    assert(!present());                   // hidden overlay stays hidden
    assert(swaps == 3 && announcements == 2);
}
"""
    with tempfile.TemporaryDirectory() as work:
        test = Path(work) / "show"
        subprocess.run(
            [os.environ.get("CXX", "c++"), "-std=c++17", "-x", "c++", "-", "-o", test],
            input=harness.replace("// PRODUCTION", loop), text=True, check=True,
        )
        subprocess.run([test], check=True)


if __name__ == "__main__":
    main()
