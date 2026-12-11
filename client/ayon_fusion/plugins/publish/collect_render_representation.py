import os

import pyblish.api

from ayon_core.pipeline import publish
from ayon_fusion.api.lib import get_frame_path


class CollectFusionRenderRepresentation(
    pyblish.api.InstancePlugin,
    publish.ColormanagedPyblishPluginMixin
):
    """Add representation of the expected files to the render instance.

    For 'local' render target the files are rendered by 'FusionRenderLocal'
    during extraction, for 'frames' they already exist.
    """

    order = pyblish.api.CollectorOrder + 0.1
    label = "Collect Render Representation"
    hosts = ["fusion"]
    families = ["render.local", "render.frames"]

    def process(self, instance):
        expected_files = instance.data["expectedFiles"]
        start = instance.data["frameStart"] - instance.data["handleStart"]

        path = expected_files[0]
        _, padding, ext = get_frame_path(path)

        files = [os.path.basename(f) for f in expected_files]
        if len(expected_files) == 1:
            files = files[0]

        repre = {
            "name": ext[1:],
            "ext": ext[1:],
            "frameStart": f"%0{padding}d" % start,
            "files": files,
            "stagingDir": os.path.dirname(path),
        }
        if instance.data.get("review", False):
            repre["tags"] = ["review"]

        self.set_representation_colorspace(
            representation=repre,
            context=instance.context,
        )
        instance.data.setdefault("representations", []).append(repre)
