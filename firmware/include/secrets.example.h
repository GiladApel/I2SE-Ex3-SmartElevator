// Copy to secrets.h (git-ignored, never committed) and fill in a 2.4 GHz network, e.g. a phone
// hotspot that the PC joins too. Without secrets.h the board runs the serial loop only.
#pragma once

#define ELEVCORE_WIFI_SSID "your-hotspot"
#define ELEVCORE_WIFI_PASSWORD "change-me"
