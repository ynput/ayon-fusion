"""Import workfiles into your current comp.
As all imported nodes are free floating and will probably be changed there
is no update or reload function added for this plugin
"""

from ayon_fusion.api import get_bmd_library
from ayon_fusion.api.plugin import FusionLoadPlugin


class FusionLoadWorkfile(FusionLoadPlugin):
    """Load the content of a workfile into Fusion"""

    product_base_types = {"workfile"}
    representations = {"*"}
    extensions = {"comp"}

    label = "Load Workfile"
    order = -10
    icon = {"type": "awesome-font", "name": "fa.code-fork", "color": "orange"}

    def _load_representation(self, item):
        # Paste the content of the file into the current comp
        path = self.filepath_from_context(item.context)
        self.get_comp().Paste(get_bmd_library().readfile(path))
        return []

    def can_switch_container(self, container):
        # Pasted tools are no container to switch to
        return False
