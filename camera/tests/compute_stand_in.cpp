// Takes the place of librospider_compute.so: its first computation fails, the later ones find nothing.
#include "rospider_compute.h"

struct rc_context {
  bool failed = false;
};

extern "C" {

int32_t rc_abi_version(void) { return RC_ABI_VERSION; }

rc_status rc_open(rc_backend /*wanted*/, rc_context** out) {
  *out = new rc_context;
  return RC_OK;
}

rc_status rc_features(rc_context* context, const rc_gray8* /*picture*/, const rc_features_options* /*options*/,
                      rc_feature* /*out*/, int32_t /*capacity*/, int32_t* count) {
  *count = 0;
  if (context->failed) return RC_OK;
  context->failed = true;
  return RC_NO_MEMORY;
}

const char* rc_backend_name(const rc_context* /*context*/) { return "cpu"; }
const char* rc_last_error(const rc_context* /*context*/) { return "the stand-in failed"; }
void rc_close(rc_context* context) { delete context; }

}  // extern "C"
