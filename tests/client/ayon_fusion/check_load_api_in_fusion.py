"""Check the load plugins in a running Fusion with published data.

For each tool load plugin: load three copies in one batch, undo and redo
the load, list the containers twice, list them with the scene inventory's
controller and select them with its inventory action, update them to
another version with the controller, switch them and remove them with the
controller. One undo reverts each load, update and switch, redo restores
it. Fusion's undo doesn't revert data set with 'SetData', so after undoing
an update the tools load the old files but their container data keeps the
new representation; the check prints it. The workfile loader pastes a
workfile. Containers loaded by the legacy sequence loader of a git
ref are updated and removed by the new plugin.

Uses the representations of 'CASES' in AYON project 'test' and works in
Fusion's current comp, which must be unsaved. Tools it creates are deleted.

    python tests/client/ayon_fusion/check_load_api_in_fusion.py
        --ayon-core <ayon-core>/client
        --site-packages <ayon-core>/.venv/Lib/site-packages

Needs AYON_SERVER_URL, AYON_API_KEY and AYON_BUNDLE_NAME in the environment.
"""
import argparse
import os
import tempfile
import traceback

import fusion_session

# Load plugin, representation to load, version to update to and the
#   plugin and representation to switch to.
CASES = [
    (
        "FusionLoadSequence",
        ("/apps/fusion", "renderCompositingMain", 1, "exr"),
        23,
        ("FusionLoadSequence",
         ("/apps/fusion", "renderCompositingShort", 39, "exr")),
    ),
    (
        "FusionLoadAlembicMesh",
        ("/apps/maya", "pointcacheMain", 11, "abc"),
        12,
        ("FusionLoadFBXMesh", ("/apps/blender", "cameraMain", 3, "fbx")),
    ),
    (
        "FusionLoadFBXMesh",
        ("/apps/blender", "cameraMain", 3, "fbx"),
        4,
        ("FusionLoadFBXMesh",
         ("/sweep/ayon-blender/fbx_maya_179", "modelMayaFbx", 1, "fbx")),
    ),
    (
        "FusionLoadUSD",
        ("/apps/maya", "modelMain", 3, "usd"),
        4,
        ("FusionLoadUSD", ("/apps/maya", "usdMain", 1, "usd")),
    ),
]
WORKFILE = ("/apps/fusion", "workfileCompositing", 1, "comp")
FILE_INPUTS = {
    "Loader": "Clip",
    "SurfaceAlembicMesh": "Filename",
    "SurfaceFBXMesh": "ImportFile",
    "uLoader": "Filename",
}


class Checker:
    def __init__(self):
        self.failures = []

    def check(self, label, condition, detail=""):
        status = "PASS" if condition else "FAIL"
        print(f"  {status} {label}" + (f": {detail}" if detail else ""),
              flush=True)
        if not condition:
            self.failures.append(label)


def norm(path):
    return os.path.normcase(os.path.normpath(path)) if path else path


def tool_file(comp, tool):
    value = tool.GetInput(FILE_INPUTS[tool.ID])
    return norm(comp.MapPath(value))


def tool_states(comp, names):
    """File of each tool, None for a missing tool."""
    states = []
    for name in names:
        tool = comp.FindTool(name)
        states.append(None if tool is None else tool_file(comp, tool))
    return states


def check_undo(checker, comp, label, names, repre_id, before, after):
    """One undo restores 'before', redo restores 'after'.

    Args:
        names (list[str]): Tools before the operation.
        repre_id (str): Representation of the tools before the operation,
            the check prints whether their data has it after the undo.
        before (Callable[[], bool]): Checks the state before the operation.
        after (Callable[[], bool]): Checks the state after the operation.

    """
    comp.Undo(1)
    checker.check(f"one undo reverts the {label}", before())
    reverted = all(
        (tool := comp.FindTool(name)) is not None
        and tool.GetData("avalon.representation") == repre_id
        for name in names
    )
    print(f"  NOTE representation data reverted by the undo: {reverted}",
          flush=True)
    comp.Redo(1)
    checker.check(f"redo restores the {label}", after())


def check_tool_case(checker, host, comp, case, repre_ids):
    from ayon_core.pipeline.load import LoadContext
    from ayon_core.tools.sceneinventory import SceneInventoryController

    identifier, spec, update_version, (switch_id, switch_spec) = case
    print(f"== {identifier}", flush=True)
    load_context = LoadContext(host)
    plugin = load_context.get_plugin(identifier)
    checker.check("is a load plugin", plugin is not None
                  and type(plugin).__name__ == identifier, repr(plugin))
    before = fusion_session.tool_names(comp)

    # Load three copies in one batch
    repre_id = repre_ids[spec]
    result = load_context.load_representations(identifier, [repre_id] * 3)
    errors = [item.error for item in result.errors]
    checker.check("load 3 in one batch", result.success, str(errors))
    containers = result.containers
    names = [container.scene_identifier for container in containers]
    checker.check("3 containers with unique names",
                  len(set(names)) == 3, str(names))
    path = norm(plugin.filepath_from_context(result.items[0].item.context))
    tools = [comp.FindTool(name) for name in names]
    checker.check(
        f"tools are {plugin.tool_type} with the file",
        all(tool is not None and tool.ID == plugin.tool_type
            and tool_file(comp, tool) == path for tool in tools),
        path,
    )
    flow = comp.CurrentFrame.FlowView
    positions = [flow.GetPosTable(tool) for tool in tools]
    # Fusion rounds positions it is given to the grid
    checker.check(
        "tools placed below the first",
        all(abs(pos[1] - positions[0][1]) < 0.1
            and abs(pos[2] - positions[0][2] - index) < 0.1
            for index, pos in enumerate(positions)),
        str(positions),
    )

    # One undo step for the whole batch
    comp.Undo(1)
    remaining = [name for name in names if comp.FindTool(name) is not None]
    checker.check("one undo removes the batch", not remaining, str(remaining))
    comp.Redo(1)
    checker.check("redo restores the batch",
                  all(comp.FindTool(name) is not None for name in names))

    # Listing
    listed = LoadContext(host).get_containers()
    listed_again = LoadContext(host).get_containers()
    checker.check("listed with the plugin and representation", all(
        name in listed
        and listed[name].load_plugin_identifier == identifier
        and listed[name].representation_id == repre_id
        for name in names
    ))
    checker.check("scene identifiers stable across listings",
                  set(listed) == set(listed_again))

    # Scene inventory: items, an inventory action on their host records
    controller = SceneInventoryController(host)
    item_ids = {item.item_id for item in controller.get_container_items()}
    checker.check("scene inventory lists the containers",
                  set(names) <= item_ids, str(sorted(item_ids)))
    records = controller.get_containers_by_item_ids(names)
    action = get_inventory_action("FusionSelectContainers")
    action().process(list(records.values()))
    selected = {tool.Name for tool in comp.GetToolList(True).values()}
    checker.check("inventory action selects the tools",
                  selected == set(names), str(sorted(selected)))

    # Update with the scene inventory
    loaded = tool_states(comp, names)
    errors = controller.update_containers(names, [update_version] * 3)
    checker.check(f"update to v{update_version:03d}", not errors,
                  str(errors))
    tools = [comp.FindTool(name) for name in names]
    new_repre_id = tools[0].GetData("avalon.representation")
    checker.check(
        "tools store the new representation",
        new_repre_id != repre_id and all(
            tool.GetData("avalon.representation") == new_repre_id
            for tool in tools
        ),
    )
    update_path = norm(plugin.filepath_from_context(
        controller.get_load_context().get_representation_contexts(
            [new_repre_id]
        )[new_repre_id]
    ))
    checker.check("tools load the new file", all(
        tool_file(comp, tool) == update_path for tool in tools
    ), update_path)
    updated = tool_states(comp, names)
    check_undo(
        checker, comp, "update", names, repre_id,
        lambda: tool_states(comp, names) == loaded,
        lambda: tool_states(comp, names) == updated,
    )

    # Switch, with a tool downstream of the first container
    downstream = None
    if switch_id != identifier:
        comp.Lock()
        downstream = comp.AddTool("Merge3D", positions[0][1] + 2,
                                  positions[0][2])
        downstream.SceneInput1.ConnectTo(tools[0].FindMainOutput(1))
        comp.Unlock()
    load_context = LoadContext(host)
    containers = [load_context.get_container_by_id(name) for name in names]
    switch_repre_id = repre_ids[switch_spec]
    switch_context = load_context.get_representation_contexts(
        [switch_repre_id]
    )[switch_repre_id]
    before_switch = tool_states(comp, names)
    result = load_context.switch_containers(
        switch_id, [(container, switch_context) for container in containers]
    )
    errors = [item.error for item in result.errors]
    checker.check(f"switch to {switch_id} {switch_spec[1]}", result.success,
                  str(errors))
    switched = result.containers
    switch_plugin = load_context.get_plugin(switch_id)
    checker.check("switched containers point to the new representation", all(
        container.representation_id == switch_repre_id
        and container.load_plugin_identifier == switch_id
        for container in switched
    ))
    switched_names = [container.scene_identifier for container in switched]
    checker.check("switched tools exist", all(
        (tool := comp.FindTool(name)) is not None
        and tool.ID == switch_plugin.tool_type
        and tool.GetData("avalon.representation") == switch_repre_id
        and tool.GetData("avalon.loader") == switch_id
        for name in switched_names
    ), str(switched_names))
    switched_states = tool_states(comp, switched_names)
    new_names = set(switched_names) - set(names)

    def switch_reverted():
        if downstream is not None:
            connected = downstream.SceneInput1.GetConnectedOutput()
            if connected is None or connected.GetTool().Name != names[0]:
                return False
        return (
            tool_states(comp, names) == before_switch
            and all(comp.FindTool(name) is None for name in new_names)
        )

    check_undo(
        checker, comp, "switch", names, new_repre_id, switch_reverted,
        lambda: tool_states(comp, switched_names) == switched_states,
    )
    if switch_id != identifier:
        gone = all(comp.FindTool(name) is None for name in names)
        checker.check("old tools removed", gone)
        new_positions = [
            flow.GetPosTable(comp.FindTool(name)) for name in switched_names
        ]
        checker.check(
            "new tools in place of the old ones",
            all(abs(new[1] - old[1]) < 0.1 and abs(new[2] - old[2]) < 0.1
                for new, old in zip(new_positions, positions)),
            str(new_positions),
        )
        connected = downstream.SceneInput1.GetConnectedOutput()
        checker.check(
            "downstream tool connected to the new tool",
            connected is not None
            and connected.GetTool().Name == switched_names[0],
        )
        downstream.Delete()
    listed = LoadContext(host).get_containers()
    checker.check("switched containers listed",
                  all(name in listed for name in switched_names))

    # Remove with the scene inventory
    errors = SceneInventoryController(host).remove_containers(switched_names)
    checker.check("remove", not errors, str(errors))
    left = fusion_session.tool_names(comp) - before
    checker.check("tools removed", not left, str(sorted(left)))


def get_inventory_action(name):
    from ayon_core.pipeline import (
        discover_inventory_actions,
        register_inventory_action_path,
    )
    from ayon_fusion.api.pipeline import INVENTORY_PATH

    register_inventory_action_path(INVENTORY_PATH)
    return next(
        action for action in discover_inventory_actions()
        if action.__name__ == name
    )


def check_workfile(checker, host, comp, repre_ids):
    from ayon_core.pipeline.load import LoadContext

    print("== FusionLoadWorkfile", flush=True)
    before = fusion_session.tool_names(comp)
    load_context = LoadContext(host)
    result = load_context.load_representations(
        "FusionLoadWorkfile", [repre_ids[WORKFILE]]
    )
    checker.check("load", result.success,
                  str([item.error for item in result.errors]))
    pasted = fusion_session.tool_names(comp) - before
    checker.check("tools pasted", bool(pasted), str(sorted(pasted)))
    checker.check("no container", not result.containers)
    any_container = next(iter(LoadContext(host).get_containers().values()),
                         None)
    if any_container is not None:
        checker.check(
            "containers can't be switched to it",
            not load_context.can_switch_container(
                "FusionLoadWorkfile", any_container
            ),
        )
    fusion_session.delete_tools(comp, pasted)


def check_legacy_containers(checker, host, comp, repre_ids, legacy_ref):
    """Containers of a legacy loader are managed by the new plugin."""
    from ayon_core.pipeline import (
        deregister_loader_plugin_path,
        register_loader_plugin_path,
    )
    from ayon_core.pipeline.load import (
        LoadContext,
        discover_loader_plugins,
        get_representation_context,
        load_with_repre_context,
    )

    print(f"== legacy FusionLoadSequence of {legacy_ref}", flush=True)
    directory = tempfile.mkdtemp(prefix="ayon_fusion_legacy_")
    fusion_session.write_legacy_loaders(
        directory, legacy_ref, ["load_sequence.py"]
    )
    register_loader_plugin_path(directory)
    try:
        legacy_cls = next(
            plugin for plugin in discover_loader_plugins()
            if plugin.__name__ == "FusionLoadSequence"
        )
        spec, update_version = CASES[0][1], CASES[0][2]
        context = get_representation_context(
            host.get_current_project_name(), repre_ids[spec]
        )
        before = fusion_session.tool_names(comp)
        load_with_repre_context(legacy_cls, context)
        names = list(fusion_session.tool_names(comp) - before)
    finally:
        deregister_loader_plugin_path(directory)

    load_context = LoadContext(host)
    containers = [load_context.get_container_by_id(name) for name in names]
    checker.check("legacy container listed for the new plugin", all(
        container is not None
        and type(load_context.get_plugin(
            container.load_plugin_identifier
        )).__name__ == "FusionLoadSequence"
        for container in containers
    ), str(names))
    result = load_context.update_containers(containers, update_version)
    checker.check("new plugin updates it", result.success,
                  str([item.error for item in result.errors]))
    result = load_context.remove_containers(containers)
    checker.check("new plugin removes it", result.success,
                  str([item.error for item in result.errors]))
    checker.check("tool removed", fusion_session.tool_names(comp) == before)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    fusion_session.add_arguments(parser)
    parser.add_argument("--legacy-ref", default="origin/develop")
    args = parser.parse_args()
    host, comp = fusion_session.setup(args)

    specs = [case[1] for case in CASES] + [case[3][1] for case in CASES]
    specs.append(WORKFILE)
    repre_ids = fusion_session.get_representation_ids(args.project, specs)

    checker = Checker()
    before = fusion_session.tool_names(comp)
    try:
        for case in CASES:
            check_tool_case(checker, host, comp, case, repre_ids)
        check_workfile(checker, host, comp, repre_ids)
        check_legacy_containers(checker, host, comp, repre_ids,
                                args.legacy_ref)
    except Exception:
        traceback.print_exc()
        checker.failures.append("exception")
    finally:
        fusion_session.delete_tools(
            comp, fusion_session.tool_names(comp) - before
        )

    print()
    if checker.failures:
        print(f"FAILED: {checker.failures}")
        raise SystemExit(1)
    print("All checks passed")


if __name__ == "__main__":
    main()
