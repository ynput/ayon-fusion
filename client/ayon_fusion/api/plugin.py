from __future__ import annotations

import collections
import contextlib
from copy import deepcopy
import os
from typing import Any

from ayon_fusion.api import (
    get_current_comp,
    comp_lock_and_undo_chunk,
)

from ayon_core.lib import (
    BoolDef,
    EnumDef,
)
from ayon_core.pipeline import (
    Creator,
    CreatedInstance,
    AVALON_INSTANCE_ID,
    AYON_INSTANCE_ID,
)
from ayon_core.pipeline.load import (
    ContainerItem,
    LoadError,
    LoadItem,
    LoadItemResult,
    LoadPlugin,
    RepresentationContext,
)
from ayon_core.pipeline.template_data import get_template_data
from ayon_core.pipeline.workfile import get_workdir

from .pipeline import imprint_container, ls, parse_container

# Position for 'comp.AddTool' to let Fusion find a free place for the tool
AUTO_POSITION = -32768


def get_position(frame, tool) -> tuple[float, float]:
    """Position of a tool in the flow of a frame."""
    position = frame.FlowView.GetPosTable(tool)
    return position[1], position[2]


class GenericCreateSaver(Creator):
    skip_discovery = True
    default_variants = ["Main", "Mask"]
    description = "Fusion Saver to generate image sequence"
    icon = "fa5.eye"

    instance_attributes = [
        "reviewable"
    ]

    settings_category = "fusion"

    image_format = "exr"

    default_render_target = "local"

    # TODO: This should be renamed together with Nuke so it is aligned
    temp_rendering_path_template = (
        "{workdir}/renders/fusion/{product[name]}/"
        "{product[name]}.{frame}.{ext}"
    )

    def create(self, product_name, instance_data, pre_create_data):
        self.pass_pre_attributes_to_instance(instance_data, pre_create_data)

        product_type = instance_data.get("productType")
        if not product_type:
            product_type = self.product_base_type

        instance = CreatedInstance(
            product_base_type=self.product_base_type,
            product_type=product_type,
            product_name=product_name,
            data=instance_data,
            creator=self,
        )
        data = instance.data_to_store()
        comp = get_current_comp()
        with comp_lock_and_undo_chunk(comp):
            args = (-32768, -32768)  # Magical position numbers
            saver = comp.AddTool("Saver", *args)

            self._update_tool_with_data(saver, data=data)

        # Register the CreatedInstance
        self._imprint(saver, data)

        # Insert the transient data
        instance.transient_data["tool"] = saver

        self._add_instance_to_context(instance)

        return instance

    def collect_instances(self):
        comp = get_current_comp()
        tools = comp.GetToolList(False, "Saver").values()
        for tool in tools:
            data = self.get_managed_tool_data(tool)
            if not data:
                continue

            # Add instance
            created_instance = CreatedInstance.from_existing(data, self)

            # Collect transient data
            created_instance.transient_data["tool"] = tool

            self._add_instance_to_context(created_instance)

    def update_instances(self, update_list):
        for created_inst, _changes in update_list:
            new_data = created_inst.data_to_store()
            tool = created_inst.transient_data["tool"]
            self._update_tool_with_data(tool, new_data)
            self._imprint(tool, new_data)

    def remove_instances(self, instances):
        for instance in instances:
            # Remove the tool from the scene

            tool = instance.transient_data["tool"]
            if tool:
                tool.Delete()

            # Remove the collected CreatedInstance to remove from UI directly
            self._remove_instance_from_context(instance)

    def _imprint(self, tool, data):
        # Save all data in a "openpype.{key}" = value data

        # Instance id is the tool's name so we don't need to imprint as data
        data.pop("instance_id", None)

        active = data.pop("active", None)
        if active is not None:
            # Use active value to set the passthrough state
            tool.SetAttrs({"TOOLB_PassThrough": not active})

        for key, value in data.items():
            tool.SetData(f"openpype.{key}", value)

    def _update_tool_with_data(self, tool, data):
        """Update tool node name and output path based on product data"""
        if "productName" not in data:
            return

        original_product_name = tool.GetData("openpype.productName")
        original_format = tool.GetData(
            "openpype.creator_attributes.image_format"
        )

        product_name = data["productName"]
        if (
            original_product_name != product_name
            or tool.GetData("openpype.task") != data["task"]
            or tool.GetData("openpype.folderPath") != data["folderPath"]
            or original_format != data["creator_attributes"]["image_format"]
        ):
            self._configure_saver_tool(data, tool, product_name)

    def _configure_saver_tool(self, data, tool, product_name):
        formatting_data = deepcopy(data)

        # get frame padding from anatomy templates
        frame_padding = self.project_anatomy.templates_obj.frame_padding

        # get output format
        ext = data["creator_attributes"]["image_format"]

        # Product name and type
        product_type = formatting_data["productType"]
        product_base_type = formatting_data["productBaseType"]
        f_product_name = formatting_data["productName"]

        # Get instance context entities
        project_entity = self.create_context.get_current_project_entity()
        folder_path: str = data["folderPath"]
        task_name: str = data["task"]
        folder_entity = None
        task_entity = None
        if folder_path:
            folder_entity = self.create_context.get_folder_entity(folder_path)
            if task_name:
                task_entity = self.create_context.get_task_entity(
                    folder_path, task_name)

        # Note: This may error when no task is set for the instance
        #  however default render template would include task name anyway
        #  disallowing the instance to have no task set at an earlier stage
        #  already.
        workdir = get_workdir(
            project_entity=project_entity,
            folder_entity=folder_entity,
            task_entity=task_entity,
            host_name=self.create_context.host_name,
            anatomy=self.project_anatomy,
            project_settings=self.create_context.get_current_project_settings(),
        )

        formatting_data.update({
            "workdir": workdir,
            "frame": "0" * frame_padding,
            "ext": ext,
            "product": {
                "name": f_product_name,
                "type": product_type,
                "basetype": product_base_type,
            },
            # Backwards compatibility
            "subset": f_product_name,
            "family": product_type,
        })

        # build file path to render
        temp_rendering_path_template = (
            self.temp_rendering_path_template
            .replace("{task}", "{task[name]}")
        )

        extra_data = get_template_data(
            project_entity,
            folder_entity,
            task_entity,
            host_name=self.create_context.host_name,
            settings=self.create_context.get_current_project_settings(),
        )
        anatomy = self.create_context.project_anatomy
        extra_data["root"] = anatomy.roots
        formatting_data.update(extra_data)

        filepath = temp_rendering_path_template.format(**formatting_data)

        comp = get_current_comp()
        tool["Clip"] = comp.ReverseMapPath(os.path.normpath(filepath))

        # Rename tool
        if tool.Name != product_name:
            print(f"Renaming {tool.Name} -> {product_name}")
            tool.SetAttrs({"TOOLS_Name": product_name})

    def get_managed_tool_data(self, tool):
        """Return data of the tool if it matches creator identifier"""
        data = tool.GetData("openpype")
        if not isinstance(data, dict):
            return

        if (
            data.get("creator_identifier") != self.identifier
            or data.get("id") not in {
                AYON_INSTANCE_ID, AVALON_INSTANCE_ID
            }
        ):
            return

        # Get active state from the actual tool state
        attrs = tool.GetAttrs()
        passthrough = attrs["TOOLB_PassThrough"]
        data["active"] = not passthrough

        # Override publisher's UUID generation because tool names are
        # already unique in Fusion in a comp
        data["instance_id"] = tool.Name

        return data

    def get_instance_attr_defs(self):
        """Settings for publish page"""
        return self.get_pre_create_attr_defs()

    def pass_pre_attributes_to_instance(self, instance_data, pre_create_data):
        creator_attrs = instance_data["creator_attributes"] = {}
        for pass_key in pre_create_data.keys():
            creator_attrs[pass_key] = pre_create_data[pass_key]

    def _get_render_target_enum(self):
        rendering_targets = {
            "local": "Local machine rendering",
            "frames": "Use existing frames",
        }
        if "farm_rendering" in self.instance_attributes:
            rendering_targets["farm"] = "Farm rendering"

        return EnumDef(
            "render_target",
            label="Render target",
            items=rendering_targets,
            default=self.default_render_target,
        )

    def _get_reviewable_bool(self):
        return BoolDef(
            "review",
            label="Review",
            default=("reviewable" in self.instance_attributes),
        )

    def _get_image_format_enum(self):
        image_format_options = ["exr", "tga", "tif", "png", "jpg", "dpx"]
        return EnumDef(
            "image_format",
            label="Output Image Format",
            items=image_format_options,
            default=self.image_format,
        )


class FusionLoadPlugin(LoadPlugin):
    """Base class for Fusion load plugins.

    A container is one tool in the current comp, the tool's name is the
        container's scene identifier. The tool is kept in 'transient_data',
        the record of 'ls()' as 'host_record' for inventory actions. Each
        load operation runs with the comp locked in one undo chunk, see
        'operation_scope'.
    """
    skip_discovery = True
    settings_category = "fusion"

    def get_comp(self):
        return self.load_context.host.get_current_comp()

    @contextlib.contextmanager
    def operation_scope(self, operation: str):
        """Lock the comp in one undo chunk, shared by all Fusion plugins.

        Locking the comp also suppresses dialogs, e.g. for missing files.
        """
        comp = self.get_comp()
        if comp is None:
            yield
            return
        with comp_lock_and_undo_chunk(comp, f"AYON {operation.capitalize()}"):
            yield

    def get_tool(self, container: ContainerItem):
        return container.transient_data["tool"]

    def collect_containers(self) -> list[ContainerItem]:
        data = self.load_context.collection_shared_data
        records_by_loader = data.get("fusion_containers")
        if records_by_loader is None:
            records_by_loader = collections.defaultdict(list)
            for record in ls():
                records_by_loader[record["loader"]].append(record)
            data["fusion_containers"] = records_by_loader
        return [
            self.container_from_record(record)
            for record in records_by_loader.get(self.identifier, [])
        ]

    def container_from_record(self, record: dict[str, Any]) -> ContainerItem:
        """Container of a tool, as 'parse_container' reads it."""
        return ContainerItem(
            load_plugin_identifier=self.identifier,
            scene_identifier=record["objectName"],
            project_name=(
                record.get("project_name")
                or self.load_context.get_project_name()
            ),
            representation_id=record["representation"],
            label=record["name"],
            namespace=record["namespace"],
            transient_data={"host_record": record, "tool": record["_tool"]},
        )

    def container_from_tool(self, tool) -> ContainerItem:
        return self.container_from_record(parse_container(tool))

    def containerise(
        self, tool, context: RepresentationContext
    ) -> ContainerItem:
        """Imprint the tool as container of this plugin."""
        imprint_container(
            tool,
            name=context.product_name,
            namespace=context.folder_entity["name"],
            context=context.to_legacy_dict(),
            loader=self.identifier,
        )
        return self.container_from_tool(tool)

    def imprint_representation(
        self, tool, context: RepresentationContext
    ) -> None:
        tool.SetData("avalon.representation", context.representation_id)
        tool.SetData("avalon.project_name", context.project_name)

    def remove(self, container: ContainerItem) -> None:
        self.get_tool(container).Delete()


class ToolLoadPlugin(FusionLoadPlugin):
    """Load a file into a new tool of 'tool_type'.

    The path is set on the tool's 'file_input'. Fusion finds a free place
        for the first tool of a batch, the others are put below it: letting
        Fusion place each tool is about ten times slower than placing it.
        A tool that replaces a container in a switch takes the old tool's
        place and its outputs.
    """
    skip_discovery = True
    tool_type: str = ""
    file_input: str = ""

    def get_tool(self, container: ContainerItem):
        tool = super().get_tool(container)
        if (
            container.load_plugin_identifier == self.identifier
            and tool.ID != self.tool_type
        ):
            raise LoadError(
                f"Tool '{container.scene_identifier}' is not a"
                f" {self.tool_type}"
            )
        return tool

    def add_tools(self, items: list[LoadItem]) -> list:
        """Add a tool for each item."""
        comp = self.get_comp()
        frame = comp.CurrentFrame
        tools = []
        first = position = None
        for item in items:
            x = y = AUTO_POSITION
            if frame is not None and item.replaces is not None:
                x, y = get_position(frame, self.get_tool(item.replaces))
            elif frame is not None and first is not None:
                if position is None:
                    position = get_position(frame, first)
                position = (position[0], position[1] + 1)
                x, y = position
            tool = comp.AddTool(self.tool_type, x, y)
            if first is None and item.replaces is None:
                first = tool
            tools.append(tool)
        return tools

    def load(self, item: LoadItem) -> list[ContainerItem]:
        return [self._load_tool(self.add_tools([item])[0], item)]

    def load_batch(self, items: list[LoadItem]) -> list[LoadItemResult]:
        results = []
        for item, tool in zip(items, self.add_tools(items)):
            try:
                containers = [self._load_tool(tool, item)]
                results.append(LoadItemResult(item, containers))
            except Exception as exc:
                self.log.warning("Load failed", exc_info=True)
                results.append(LoadItemResult.from_exception(item, exc))
        return results

    def _load_tool(self, tool, item: LoadItem) -> ContainerItem:
        try:
            container = self.load_tool(tool, item)
        except Exception:
            tool.Delete()
            raise
        if item.replaces is not None:
            old_output = self.get_tool(item.replaces).FindMainOutput(1)
            new_output = tool.FindMainOutput(1)
            if old_output is not None and new_output is not None:
                for tool_input in old_output.GetConnectedInputs().values():
                    tool_input.ConnectTo(new_output)
        return container

    def load_tool(self, tool, item: LoadItem) -> ContainerItem:
        """Set up a new tool for the item and containerise it."""
        context = item.context
        tool[self.file_input] = self.filepath_from_context(context)
        return self.containerise(tool, context)

    def update(
        self, container: ContainerItem, context: RepresentationContext
    ) -> None:
        tool = self.get_tool(container)
        tool[self.file_input] = self.filepath_from_context(context)
        self.imprint_representation(tool, context)
