"""Benchmark the load API against the legacy loaders in Fusion.

Loads, lists, updates and removes N containers of the sequence and the
Alembic loader with:
- legacy: the loaders of a git ref (default 'origin/develop'), called the
    way the loader tool and the scene inventory of ayon-core develop do,
    one item at a time.
- new: the load plugins of this checkout through 'LoadContext'.

Both load the same published representation N times and update to the
same other version. "loader only" updates get the target context passed,
the "scene inventory" rows include the server queries for it.

Works in Fusion's current comp, which must be unsaved. Tools it creates
are deleted.

    python tests/client/ayon_fusion/benchmark_load_api.py
        --ayon-core <ayon-core>/client
        --site-packages <ayon-core>/.venv/Lib/site-packages
        --count 100

Needs AYON_SERVER_URL, AYON_API_KEY and AYON_BUNDLE_NAME in the environment.
"""
import argparse
import tempfile
import time

import fusion_session

# Load plugin, representation to load and representation to update to
CASES = [
    (
        "FusionLoadSequence",
        ("/apps/fusion", "renderCompositingMain", 1, "exr"),
        ("/apps/fusion", "renderCompositingMain", 23, "exr"),
    ),
    (
        "FusionLoadAlembicMesh",
        ("/apps/maya", "pointcacheMain", 11, "abc"),
        ("/apps/maya", "pointcacheMain", 12, "abc"),
    ),
]
LEGACY_FILES = ["load_sequence.py", "load_alembic.py"]


class Timings:
    def __init__(self):
        self.rows = []

    def measure(self, label, func):
        start = time.perf_counter()
        result = func()
        seconds = time.perf_counter() - start
        self.rows.append((label, seconds))
        print(f"{label}: {seconds:.3f}s", flush=True)
        return result


def legacy_ls(comp):
    """Container records like 'ls' of develop, with the '_tool' object."""
    from ayon_fusion.api.pipeline import parse_container

    records = []
    for tool in comp.GetToolList(False).values():
        record = parse_container(tool)
        if record:
            record["_tool"] = tool
            records.append(record)
    return records


def count_tools(comp, tool_type):
    return len(comp.GetToolList(False, tool_type))


def bench_legacy(timings, host, comp, legacy_cls, context, update_context,
                 count):
    from ayon_core.pipeline.load import (
        load_with_repre_context,
        remove_container,
        update_container,
    )

    name = legacy_cls.__name__
    before = fusion_session.tool_names(comp)
    timings.measure(
        f"legacy {name} load {count}",
        lambda: [load_with_repre_context(legacy_cls, context)
                 for _ in range(count)],
    )
    created = fusion_session.tool_names(comp) - before
    merges = count_tools(comp, "Merge") + count_tools(comp, "Merge3D")
    print(f"  legacy load also created {merges} Merge tools", flush=True)
    comp.Undo(1)
    print(f"  one undo after legacy load leaves {len(legacy_ls(comp))}"
          " containers", flush=True)
    comp.Redo(1)

    records = timings.measure(
        f"legacy list {count} (develop 'ls')", lambda: legacy_ls(comp)
    )
    timings.measure(
        f"legacy {name} update {count} (loader only)",
        lambda: [legacy_cls().update(record, update_context)
                 for record in records],
    )
    version = context["version"]["version"]
    records = legacy_ls(comp)
    timings.measure(
        f"legacy {name} update {count} (update_container, scene inventory)",
        lambda: [update_container(record, version) for record in records],
    )
    records = legacy_ls(comp)
    timings.measure(
        f"legacy {name} remove {count} (loader only)",
        lambda: [legacy_cls().remove(record) for record in records],
    )
    assert not legacy_ls(comp)
    fusion_session.delete_tools(comp, created)

    for _ in range(count):
        load_with_repre_context(legacy_cls, context)
    created = fusion_session.tool_names(comp) - before
    records = legacy_ls(comp)
    timings.measure(
        f"legacy {name} remove {count} (remove_container, scene inventory)",
        lambda: [remove_container(record) for record in records],
    )
    assert not legacy_ls(comp)
    fusion_session.delete_tools(comp, created)


def bench_new(timings, host, comp, identifier, context, update_context,
              count):
    from ayon_core.pipeline.load import LoadContext, LoadItem

    before = fusion_session.tool_names(comp)
    load_context = LoadContext(host)
    load_context.get_plugins()
    result = timings.measure(
        f"new {identifier} load {count}",
        lambda: load_context.load_representations(
            identifier, [LoadItem(context) for _ in range(count)]
        ),
    )
    assert result.success, result.errors[0].traceback
    created = fusion_session.tool_names(comp) - before
    merges = count_tools(comp, "Merge") + count_tools(comp, "Merge3D")
    print(f"  new load also created {merges} Merge tools", flush=True)
    comp.Undo(1)
    print(f"  one undo after new load leaves {len(host.get_containers())}"
          " containers", flush=True)
    comp.Redo(1)

    def collect():
        load_context.reset_containers()
        return list(load_context.get_containers().values())

    containers = timings.measure(f"new list {count} (LoadContext)", collect)
    assert len(containers) == count, len(containers)
    result = timings.measure(
        f"new {identifier} update {count} (loader only)",
        lambda: load_context.change_representations(
            [(container, update_context) for container in containers]
        ),
    )
    assert result.success, result.errors[0].traceback

    def update_as_inventory():
        inventory_context = LoadContext(host)
        items = [inventory_context.container_from_host_record(record)
                 for record in host.get_containers()]
        return inventory_context.update_containers(
            items, context.version_entity["version"]
        )

    result = timings.measure(
        f"new {identifier} update {count} (update_containers,"
        " scene inventory)",
        update_as_inventory,
    )
    assert result.success, result.errors[0].traceback
    containers = collect()
    result = timings.measure(
        f"new {identifier} remove {count} (remove_containers)",
        lambda: load_context.remove_containers(containers),
    )
    assert result.success, result.errors[0].traceback
    assert not host.get_containers()
    fusion_session.delete_tools(comp, created)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    fusion_session.add_arguments(parser)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--legacy-ref", default="origin/develop")
    args = parser.parse_args()
    host, comp = fusion_session.setup(args)

    from ayon_core.pipeline import register_loader_plugin_path
    from ayon_core.pipeline.load import (
        RepresentationContext,
        discover_loader_plugins,
        get_representation_context,
    )

    if host.get_containers():
        raise RuntimeError("The current comp has containers already.")

    legacy_dir = tempfile.mkdtemp(prefix="ayon_fusion_legacy_")
    fusion_session.write_legacy_loaders(
        legacy_dir, args.legacy_ref, LEGACY_FILES
    )
    register_loader_plugin_path(legacy_dir)
    legacy_by_name = {
        plugin.__name__: plugin for plugin in discover_loader_plugins()
    }

    specs = [spec for case in CASES for spec in case[1:]]
    repre_ids = fusion_session.get_representation_ids(args.project, specs)
    contexts = {
        spec: get_representation_context(args.project, repre_ids[spec])
        for spec in specs
    }

    timings = Timings()
    for identifier, spec, update_spec in CASES:
        print(f"== {identifier}", flush=True)
        bench_legacy(
            timings, host, comp, legacy_by_name[identifier],
            contexts[spec], contexts[update_spec], args.count,
        )
        bench_new(
            timings, host, comp, identifier,
            RepresentationContext.from_legacy_dict(contexts[spec]),
            RepresentationContext.from_legacy_dict(contexts[update_spec]),
            args.count,
        )

    from ayon_fusion.api.lib import get_fusion_module

    version = get_fusion_module().GetVersion()
    version = ".".join(str(int(version[key])) for key in (1, 2, 3, 4))
    print()
    print(f"Fusion {version}, {args.count} containers per loader")
    for label, seconds in timings.rows:
        print(f"  {seconds:8.3f}s  {label}")


if __name__ == "__main__":
    main()
