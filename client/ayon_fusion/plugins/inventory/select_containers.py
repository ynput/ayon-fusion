from ayon_core.pipeline import InventoryAction


class FusionSelectContainers(InventoryAction):

    label = "Select Containers"
    icon = "mouse-pointer"
    color = "#d8d8d8"

    def process(self, containers):
        from ayon_fusion.api import (
            get_current_comp,
            comp_lock_and_undo_chunk
        )

        comp = get_current_comp()
        flow = comp.CurrentFrame.FlowView

        with comp_lock_and_undo_chunk(comp, self.label):
            # Clear selection
            flow.Select()

            # Select tool
            for container in containers:
                tool = comp.FindTool(container["objectName"])
                if tool is not None:
                    flow.Select(tool)
