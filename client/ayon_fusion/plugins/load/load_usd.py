from ayon_fusion.api.lib import get_fusion_module
from ayon_fusion.api.plugin import ToolLoadPlugin


class FusionLoadUSD(ToolLoadPlugin):
    """Load USD into Fusion

    Support for USD was added since Fusion 18.5
    """

    product_base_types = {"*"}
    representations = {"*"}
    extensions = {"usd", "usda", "usdz"}

    label = "Load USD"
    order = -10
    icon = {"type": "awesome-font", "name": "fa.code-fork", "color": "orange"}

    tool_type = "uLoader"
    file_input = "Filename"

    def apply_settings(self, project_settings):
        super().apply_settings(project_settings)
        if self.enabled:
            # Enable only in Fusion 18.5+
            version = get_fusion_module().GetVersion()
            self.enabled = (version[1], version[2]) >= (18, 5)
