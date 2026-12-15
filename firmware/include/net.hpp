// WiFi side of the board (ADR-0012): a TCP server on port 4242, announced as elevcore.local.
#pragma once

#include "elevcore/protocol.hpp"

namespace net {

// Joins WiFi and starts the server. Returns false, leaving only the serial loop, when there are
// no credentials (no secrets.h) or the network does not come up within 10 s.
bool begin();

// Serves the current TCP client's complete lines; a new client replaces the old one.
void poll(elevcore::Session& session);

}  // namespace net
