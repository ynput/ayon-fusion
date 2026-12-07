import pyblish.api

from ayon_core.pipeline import publish
from ayon_fusion.api.lib import get_render_representation


class CollectFusionRenderFrames(
    pyblish.api.InstancePlugin,
    publish.ColormanagedPyblishPluginMixin
):
    """Add representation of already rendered frames to the instance."""

    order = pyblish.api.CollectorOrder + 0.1
    label = "Collect Existing Frames"
    hosts = ["fusion"]
    families = ["render.frames"]

    def process(self, instance):
        repre = get_render_representation(instance)
        self.set_representation_colorspace(
            representation=repre,
            context=instance.context,
        )
        instance.data.setdefault("representations", []).append(repre)
