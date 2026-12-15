from ayon_fusion.api.plugin import ToolLoadPlugin


class FusionLoadAlembicMesh(ToolLoadPlugin):
    """Load Alembic mesh into Fusion"""

    product_base_types = {"pointcache", "model"}
    representations = {"*"}
    extensions = {"abc"}

    label = "Load alembic mesh"
    order = -10
    icon = {"type": "awesome-font", "name": "fa.code-fork", "color": "orange"}

    tool_type = "SurfaceAlembicMesh"
    file_input = "Filename"
