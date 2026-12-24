from ayon_fusion.api.plugin import ToolLoadPlugin


class FusionLoadFBXMesh(ToolLoadPlugin):
    """Load FBX mesh into Fusion"""

    product_base_types = {"*"}
    representations = {"*"}
    extensions = {
        "3ds",
        "amc",
        "aoa",
        "asf",
        "bvh",
        "c3d",
        "dae",
        "dxf",
        "fbx",
        "htr",
        "mcd",
        "obj",
        "trc",
    }

    label = "Load FBX mesh"
    order = -10
    icon = {"type": "awesome-font", "name": "fa.code-fork", "color": "orange"}

    tool_type = "SurfaceFBXMesh"
    file_input = "ImportFile"
