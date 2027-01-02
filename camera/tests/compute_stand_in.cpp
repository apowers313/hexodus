// Takes the place of libhexodus_compute.so: its first computation fails, the later ones find nothing.
#include "hexodus_compute.h"

struct hexodus_compute_context {
  bool failed = false;
};

extern "C" {

int32_t hexodus_compute_abi_version(void) { return HEXODUS_COMPUTE_ABI_VERSION; }

hexodus_compute_status hexodus_compute_open(hexodus_compute_backend /*wanted*/, hexodus_compute_context** out) {
  *out = new hexodus_compute_context;
  return HEXODUS_COMPUTE_OK;
}

hexodus_compute_status hexodus_compute_features(hexodus_compute_context* context,
                                                const hexodus_compute_gray8* /*picture*/,
                                                const hexodus_compute_features_options* /*options*/,
                                                hexodus_compute_feature* /*out*/, int32_t /*capacity*/,
                                                int32_t* count) {
  *count = 0;
  if (context->failed) return HEXODUS_COMPUTE_OK;
  context->failed = true;
  return HEXODUS_COMPUTE_NO_MEMORY;
}

const char* hexodus_compute_backend_name(const hexodus_compute_context* /*context*/) { return "cpu"; }
const char* hexodus_compute_last_error(const hexodus_compute_context* /*context*/) { return "the stand-in failed"; }
void hexodus_compute_close(hexodus_compute_context* context) { delete context; }

}  // extern "C"
