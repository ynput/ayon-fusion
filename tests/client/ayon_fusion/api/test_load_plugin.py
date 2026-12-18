"""Tests for the load plugins with a fake Fusion comp.

Fusion and the AYON server are not needed. Run from the repository root
with `client`, the `client` folder of ayon-core with the load API and its
`client/ayon_core/vendor/python` folder on `PYTHONPATH`:

    python -m pytest tests

The checks in a real Fusion are in `check_load_api_in_fusion.py`.
"""
import copy
import os
import sys
import unittest
import uuid
from unittest import mock

os.environ.setdefault("AYON_MENU_LABEL", "AYON")

from ayon_core.pipeline.load import (  # noqa: E402
    LoadContext,
    LoadItem,
    LoadPlugin,
    RepresentationContext,
    deregister_load_plugin_path,
    register_load_plugin_path,
)
from ayon_fusion.api.pipeline import LOAD_PATH, FusionHost  # noqa: E402
from ayon_fusion.api.plugin import AUTO_POSITION  # noqa: E402

TIME_UNDEFINED = -1000000000.0


class FakeInput:
    def __init__(self, tool, name):
        self.tool = tool
        self.name = name
        self.value = 0
        self.connected_inputs = []
        self.connected_output = None

    def __getitem__(self, time):
        return self.value

    def __setitem__(self, time, value):
        self.value = value

    def GetConnectedInputs(self):
        return {
            index: tool_input
            for index, tool_input in enumerate(self.connected_inputs, 1)
        }

    def ConnectTo(self, output):
        if self.connected_output is not None:
            self.connected_output.connected_inputs.remove(self)
        self.connected_output = output
        output.connected_inputs.append(self)


class FakeTool:
    def __init__(self, comp, tool_type, name):
        self._comp = comp
        self.ID = tool_type
        self.Name = name
        self._data = {}
        self._inputs = {}
        self._output = FakeInput(self, "Output")

    def __getitem__(self, name):
        return self._get_input(name)

    def __setitem__(self, name, value):
        self._get_input(name).value = value

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._get_input(name)

    def _get_input(self, name):
        if name not in self._inputs:
            self._inputs[name] = FakeInput(self, name)
        return self._inputs[name]

    def GetInput(self, name):
        return self._get_input(name).value

    def Comp(self):
        return self._comp

    def SetData(self, key, value):
        data = self._data
        *parents, last = key.split(".")
        for parent in parents:
            data = data.setdefault(parent, {})
        data[last] = value

    def GetData(self, key):
        data = self._data
        for part in key.split("."):
            if not isinstance(data, dict) or part not in data:
                return None
            data = data[part]
        return copy.deepcopy(data)

    def GetAttrs(self):
        return {"TOOLIT_Clip_Length": {1: 10}}

    def SetAttrs(self, attrs):
        if "TOOLS_Name" in attrs:
            self._comp.rename(self, attrs["TOOLS_Name"])

    def FindMainOutput(self, index):
        return self._output

    def Delete(self):
        self._comp.calls.append(("Delete", self.Name))
        self._comp.tools.remove(self)

    def __deepcopy__(self, memo):
        raise TypeError("un(deep)copyable object of type PyRemoteObject")


class FakeFlowView:
    def __init__(self, comp):
        self._comp = comp

    def GetPosTable(self, tool):
        x, y = self._comp.positions[tool.Name]
        return {1: x, 2: y}


class FakeFrame:
    def __init__(self, comp):
        self.FlowView = FakeFlowView(comp)


class FakeComp:
    TIME_UNDEFINED = TIME_UNDEFINED

    def __init__(self):
        self.tools = []
        self.positions = {}
        self.calls = []
        self.CurrentFrame = FakeFrame(self)
        self._auto_y = 0

    def _unique_name(self, name):
        names = {tool.Name for tool in self.tools}
        if name not in names:
            return name
        index = 1
        while f"{name}{index}" in names:
            index += 1
        return f"{name}{index}"

    def rename(self, tool, name):
        if name == tool.Name:
            return
        position = self.positions.pop(tool.Name)
        tool.Name = self._unique_name(name)
        self.positions[tool.Name] = position

    def AddTool(self, tool_type, x, y):
        self.calls.append(("AddTool", tool_type, x, y))
        tool = FakeTool(self, tool_type, self._unique_name(f"{tool_type}1"))
        if x == AUTO_POSITION:
            x, y = 0, self._auto_y
            self._auto_y += 1
        self.positions[tool.Name] = (x, y)
        self.tools.append(tool)
        return tool

    def FindTool(self, name):
        return next((tool for tool in self.tools if tool.Name == name), None)

    def GetToolList(self, selected, tool_type=None):
        self.calls.append(("GetToolList", selected, tool_type))
        return {
            float(index): tool
            for index, tool in enumerate(self.tools, start=1)
            if tool_type is None or tool.ID == tool_type
        }

    def ReverseMapPath(self, path):
        return path

    def Lock(self):
        self.calls.append(("Lock",))

    def Unlock(self):
        self.calls.append(("Unlock",))

    def StartUndo(self, name):
        self.calls.append(("StartUndo", name))

    def EndUndo(self, keep):
        self.calls.append(("EndUndo", keep))

    def count(self, name):
        return sum(1 for call in self.calls if call[0] == name)


class FakeFusion:
    def __init__(self, comp):
        self.CurrentComp = comp

    def GetVersion(self):
        return {1: 20.0, 2: 1.0, 3: 0.0, 4: 31.0}


def make_context(product_name, ext, product_base_type, path=None):
    product_id = uuid.uuid4().hex
    return RepresentationContext(
        project_entity={"name": "test"},
        folder_entity={
            "id": uuid.uuid4().hex, "name": "sh010", "path": "/shots/sh010"
        },
        product_entity={
            "id": product_id,
            "name": product_name,
            "productType": product_base_type,
            "productBaseType": product_base_type,
        },
        version_entity={
            "id": uuid.uuid4().hex,
            "version": 1,
            "productId": product_id,
            "attrib": {"frameStart": 1001, "handleStart": 0},
        },
        representation_entity={
            "id": uuid.uuid4().hex,
            "name": ext,
            "context": {"ext": ext, "product": {"name": product_name}},
            "attrib": {
                "path": path or f"/publish/{product_name}/{uuid.uuid4().hex}."
                f"{ext}"
            },
        },
    )


def _filepath_from_context(plugin, context):
    return context.representation_entity["attrib"]["path"]


class LoadPluginTestCase(unittest.TestCase):
    def setUp(self):
        self.comp = FakeComp()
        patches = [
            mock.patch.object(
                sys.modules["__main__"], "fusion", FakeFusion(self.comp),
                create=True,
            ),
            mock.patch.object(
                LoadPlugin, "filepath_from_context", _filepath_from_context
            ),
            mock.patch.object(
                LoadContext, "get_project_settings", lambda self: {}
            ),
            mock.patch.dict(os.environ, {"AYON_PROJECT_NAME": "test"}),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        register_load_plugin_path(LOAD_PATH)
        self.addCleanup(deregister_load_plugin_path, LOAD_PATH)
        self.host = FusionHost()
        patch = mock.patch(
            "ayon_fusion.api.pipeline.registered_host",
            return_value=self.host,
        )
        patch.start()
        self.addCleanup(patch.stop)

    def load(self, identifier, contexts):
        result = LoadContext(self.host).load_representations(
            identifier, [LoadItem(context) for context in contexts]
        )
        self.assertTrue(result.success, [r.error for r in result.errors])
        return result.containers


class TestLoadPlugins(LoadPluginTestCase):
    def test_plugins_are_load_plugins(self):
        plugins = LoadContext(self.host).get_plugins()
        for identifier in (
            "FusionLoadSequence",
            "FusionLoadAlembicMesh",
            "FusionLoadFBXMesh",
            "FusionLoadUSD",
            "FusionLoadWorkfile",
        ):
            self.assertEqual(type(plugins[identifier]).__name__, identifier)

    def test_load_batch_is_one_locked_undo_chunk(self):
        contexts = [make_context("renderMain", "exr", "render")
                    for _ in range(5)]

        containers = self.load("FusionLoadSequence", contexts)

        self.assertEqual(len(containers), 5)
        for name in ("Lock", "Unlock", "StartUndo", "EndUndo"):
            self.assertEqual(self.comp.count(name), 1, name)
        self.assertIn(("StartUndo", "AYON Load"), self.comp.calls)
        # Calls happen inside the lock
        self.assertEqual(self.comp.calls[0][0], "Lock")
        self.assertEqual(self.comp.calls[-1][0], "EndUndo")

    def test_batch_places_only_the_first_tool_by_fusion(self):
        contexts = [make_context("cache", "abc", "pointcache")
                    for _ in range(4)]
        self.comp.AddTool("Background", AUTO_POSITION, AUTO_POSITION)

        containers = self.load("FusionLoadAlembicMesh", contexts)

        add_calls = [call for call in self.comp.calls
                     if call[0] == "AddTool"][1:]
        self.assertEqual(add_calls[0][2:], (AUTO_POSITION, AUTO_POSITION))
        x, y = self.comp.positions[containers[0].scene_identifier]
        self.assertEqual(
            [self.comp.positions[c.scene_identifier] for c in containers],
            [(x, y + index) for index in range(4)],
        )

    def test_listed_containers(self):
        context = make_context("cache", "abc", "pointcache")
        containers = self.load("FusionLoadAlembicMesh", [context])
        tool = self.comp.FindTool(containers[0].scene_identifier)
        self.load("FusionLoadUSD", [make_context("usdMain", "usd", "usd")])

        self.comp.calls.clear()
        listed = LoadContext(self.host).get_containers()
        # One scan of the comp for all Fusion load plugins
        self.assertEqual(self.comp.count("GetToolList"), 1)
        listed_again = LoadContext(self.host).get_containers()

        self.assertEqual(list(listed), list(listed_again))
        container = listed[tool.Name]
        self.assertEqual(container.load_plugin_identifier,
                         "FusionLoadAlembicMesh")
        self.assertIs(container.transient_data["tool"], tool)
        # Inventory actions and legacy loaders get the record of 'ls'
        self.assertIs(container.transient_data["host_record"]["_tool"], tool)
        self.assertEqual(container.scene_data, {})
        self.assertEqual(container.representation_id, context.representation_id)
        self.assertEqual(tool.GetData("avalon.loader"),
                         "FusionLoadAlembicMesh")
        self.assertEqual(tool.GetData("avalon.namespace"), "sh010")
        self.assertEqual(tool["Filename"].value,
                         context.representation_entity["attrib"]["path"])

    def test_update_listed_container(self):
        containers = self.load(
            "FusionLoadFBXMesh", [make_context("camera", "fbx", "camera")]
        )
        name = containers[0].scene_identifier
        new_context = make_context("camera", "fbx", "camera")
        load_context = LoadContext(self.host)
        container = load_context.get_container_by_id(name)

        result = load_context.change_representations(
            [(container, new_context)]
        )

        self.assertTrue(result.success, [r.error for r in result.errors])
        tool = self.comp.FindTool(name)
        self.assertEqual(tool["ImportFile"].value,
                         new_context.representation_entity["attrib"]["path"])
        self.assertEqual(tool.GetData("avalon.representation"),
                         new_context.representation_id)

    def test_update_reports_the_renamed_container(self):
        containers = self.load(
            "FusionLoadSequence", [make_context("renderMain", "exr", "render")]
        )
        load_context = LoadContext(self.host)
        container = load_context.get_container_by_id(
            containers[0].scene_identifier
        )

        result = load_context.change_representations(
            [(container, make_context("renderMain", "exr", "render"))]
        )
        self.assertIs(result.containers[0], container)

        result = load_context.change_representations(
            [(container, make_context("renderOther", "exr", "render"))]
        )
        self.assertTrue(result.success, [r.error for r in result.errors])
        self.assertEqual(result.containers[0].scene_identifier, "renderOther")
        self.assertEqual(list(load_context.get_containers()), ["renderOther"])

    def test_switch_to_other_product_renames_the_tool(self):
        containers = self.load(
            "FusionLoadSequence", [make_context("renderMain", "exr", "render")]
        )
        load_context = LoadContext(self.host)
        container = load_context.get_container_by_id(
            containers[0].scene_identifier
        )
        new_context = make_context("renderOther", "exr", "render")

        result = load_context.switch_containers(
            "FusionLoadSequence", [(container, new_context)]
        )

        self.assertTrue(result.success, [r.error for r in result.errors])
        switched = result.containers[0]
        self.assertEqual(switched.scene_identifier, "renderOther")
        self.assertEqual(switched.representation_id,
                         new_context.representation_id)
        self.assertEqual(list(load_context.get_containers()), ["renderOther"])

    def test_switch_other_plugin_replaces_the_tool_in_place(self):
        containers = self.load(
            "FusionLoadAlembicMesh",
            [make_context("cache", "abc", "pointcache")],
        )
        old_name = containers[0].scene_identifier
        old_tool = self.comp.FindTool(old_name)
        merge = self.comp.AddTool("Merge3D", 5, 5)
        merge.SceneInput1.ConnectTo(old_tool.FindMainOutput(1))
        load_context = LoadContext(self.host)
        container = load_context.get_container_by_id(old_name)
        new_context = make_context("camera", "fbx", "camera")
        self.comp.calls.clear()

        result = load_context.switch_containers(
            "FusionLoadFBXMesh", [(container, new_context)]
        )

        self.assertTrue(result.success, [r.error for r in result.errors])
        # Removing the old container through its own plugin is part of the
        #   switch's undo step
        undo_names = [call[1] for call in self.comp.calls
                      if call[0] == "StartUndo"]
        self.assertEqual(undo_names, ["AYON Switch"])
        self.assertEqual(self.comp.count("Lock"), 1)
        new_name = result.containers[0].scene_identifier
        new_tool = self.comp.FindTool(new_name)
        self.assertIsNone(self.comp.FindTool(old_name))
        self.assertEqual(new_tool.ID, "SurfaceFBXMesh")
        self.assertEqual(self.comp.positions[new_name], (0, 0))
        self.assertIs(merge.SceneInput1.connected_output.tool, new_tool)
        self.assertEqual(
            {tool.ID for tool in self.comp.tools},
            {"SurfaceFBXMesh", "Merge3D"},
        )

    def test_batch_tool_replacing_a_container_takes_its_place(self):
        old = self.load(
            "FusionLoadAlembicMesh",
            [make_context("cache", "abc", "pointcache")],
        )[0]
        self.comp.positions[old.scene_identifier] = (7, 7)
        contexts = [make_context("camera", "fbx", "camera")
                    for _ in range(3)]
        items = [LoadItem(contexts[0]),
                 LoadItem(contexts[1], replaces=old),
                 LoadItem(contexts[2])]

        result = LoadContext(self.host).load_representations(
            "FusionLoadFBXMesh", items
        )

        self.assertTrue(result.success, [r.error for r in result.errors])
        positions = [self.comp.positions[c.scene_identifier]
                     for c in result.containers]
        x, y = positions[0]
        self.assertEqual(positions[1:], [(7, 7), (x, y + 1)])

    def test_failed_item_removes_its_tool(self):
        good = make_context("cache", "abc", "pointcache")
        bad = make_context("cache", "abc", "pointcache")
        bad.representation_entity["attrib"]["path"] = None

        def _filepath(plugin, context):
            path = context.representation_entity["attrib"]["path"]
            if path is None:
                raise ValueError("No path")
            return path

        with mock.patch.object(LoadPlugin, "filepath_from_context", _filepath):
            result = LoadContext(self.host).load_representations(
                "FusionLoadAlembicMesh", [LoadItem(good), LoadItem(bad)]
            )

        self.assertTrue(result.items[0].success)
        self.assertFalse(result.items[1].success)
        self.assertEqual(
            [tool.Name for tool in self.comp.tools],
            [result.items[0].containers[0].scene_identifier],
        )

    def test_operation_scope_without_a_comp(self):
        plugin = LoadContext(self.host).get_plugin("FusionLoadSequence")

        with mock.patch.object(sys.modules["__main__"].fusion,
                               "CurrentComp", None):
            with plugin.operation_scope("load"):
                pass

        self.assertEqual(self.comp.calls, [])

    def test_containers_cant_switch_to_workfile(self):
        containers = self.load(
            "FusionLoadUSD", [make_context("usdMain", "usd", "usd")]
        )
        load_context = LoadContext(self.host)
        container = load_context.get_container_by_id(
            containers[0].scene_identifier
        )

        self.assertFalse(
            load_context.can_switch_container("FusionLoadWorkfile", container)
        )


if __name__ == "__main__":
    unittest.main()
