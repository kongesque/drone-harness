// Reduced from ArduCopter's guarded throttle-mixing division.
// Non-trapping optimizations may evaluate both branches and raise 0/0 even
// when the selected branch is valid. SITL enables floating-point exceptions.
#include <fenv.h>
#include <cstdio>
#include <cstdlib>

__attribute__((noinline)) float mix(float output, float input, float hover)
{
#if defined(SITL_FP_STRICT)
    #pragma clang fp exceptions(strict)
#endif
    if (output < hover) {
        return (output - input) / (hover - input);
    }
    return output / hover;
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        return 2;
    }
    const float output = std::strtof(argv[1], nullptr);
    const float input = std::strtof(argv[2], nullptr);
    const float hover = std::strtof(argv[3], nullptr);
    feclearexcept(FE_ALL_EXCEPT);
    feenableexcept(FE_INVALID | FE_DIVBYZERO | FE_OVERFLOW);
    std::printf("%.6f\n", static_cast<double>(mix(output, input, hover)));
    return 0;
}
