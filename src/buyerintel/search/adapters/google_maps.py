"""Google Maps adapter (04_M9 s8.2 + s8.6, task M9.5.5) - UNVERIFIED.

s8.2: browser rung - open the maps search URL for `<query> in <city or
country>`, scroll the results feed with `page_action` until stable, parse
cards (name, category, rating, address, phone, website) -> IntakeRows.
No response fixture exists (the M9.5.4 google browser captures hit
captcha/JS walls, and the maps flow additionally needs a scripted scroll
loop), so per s8.2 + R3 the adapter is registered, DISABLED and reports
`unverified` - no parser is invented.
"""

from __future__ import annotations

from buyerintel.search.adapters.unverified import UnverifiedAdapter


class GoogleMapsAdapter(UnverifiedAdapter):
    name = "google_maps"
    _detail = (
        "no response fixture (browser-rung capture not performed: "
        "google pages hit captcha/consent walls in M9.5.4 and the "
        "maps feed needs a scripted scroll loop); results would be "
        "IntakeRows with name/address/phone/website"
    )
