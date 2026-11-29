"""UI components (04_M9 s10.3, task M9.6.1).

Plain render functions over Streamlit: `gate_card`, `kpi_card`,
`status_pill`, `tier_chip`, `empty_state`, `error_box`. Every status
carries a text label (color is never the only signal, s10.5); colors
come from `ui.theme` (the s10.3 tokens); every action is a normal
Streamlit widget (no custom JavaScript, s10.5).
"""

from buyerintel.ui.components.empty_state import empty_state
from buyerintel.ui.components.error_box import error_box
from buyerintel.ui.components.gate_card import gate_card
from buyerintel.ui.components.kpi_card import kpi_card
from buyerintel.ui.components.status_pill import status_pill
from buyerintel.ui.components.tier_chip import tier_chip

__all__ = [
    "empty_state",
    "error_box",
    "gate_card",
    "kpi_card",
    "status_pill",
    "tier_chip",
]
