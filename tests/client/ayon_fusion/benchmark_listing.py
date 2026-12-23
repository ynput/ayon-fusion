"""Benchmark listing containers with LoadContext in Fusion.

Loads N Alembic containers, then times 'LoadContext(host).get_containers()'
and counts the scans of the comp ('ls()') it takes. With '--legacy' a
legacy loader is registered too, so the legacy wrapper lists the host's
containers as well.

Works in Fusion's current comp, which must be unsaved. Tools it creates
are deleted.

    python tests/client/ayon_fusion/benchmark_listing.py
        --ayon-core <ayon-core>/client
        --site-packages <ayon-core>/.venv/Lib/site-packages
        --count 100 --legacy

Needs AYON_SERVER_URL, AYON_API_KEY and AYON_BUNDLE_NAME in the environment.
"""
import argparse
import statistics
import time

import fusion_session

REPRESENTATION = ("/apps/maya", "pointcacheMain", 11, "abc")


def count_scans():
    """Count calls of 'ls()', the scan of the comp for containers."""
    from ayon_fusion.api import pipeline, plugin

    calls = []
    original = pipeline.ls

    def ls():
        calls.append(None)
        return original()

    pipeline.ls = ls
    if hasattr(plugin, "ls"):
        plugin.ls = ls
    return calls


def register_legacy_loader():
    from ayon_core.pipeline import LoaderPlugin, register_loader_plugin

    class BenchmarkLegacyLoader(LoaderPlugin):
        product_types = {"*"}
        representations = {"*"}

        def load(self, context, name=None, namespace=None, options=None):
            pass

    register_loader_plugin(BenchmarkLegacyLoader)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    fusion_session.add_arguments(parser)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--repeat", type=int, default=20)
    parser.add_argument("--legacy", action="store_true",
                        help="Register a legacy loader.")
    args = parser.parse_args()
    host, comp = fusion_session.setup(args)

    from ayon_core.pipeline.load import LoadContext
    from ayon_fusion.api.pipeline import ls

    if args.legacy:
        register_legacy_loader()
    if list(host.get_containers()):
        raise RuntimeError("The current comp has containers already.")

    repre_id = fusion_session.get_representation_ids(
        args.project, [REPRESENTATION]
    )[REPRESENTATION]
    before = fusion_session.tool_names(comp)
    result = LoadContext(host).load_representations(
        "FusionLoadAlembicMesh", [repre_id] * args.count
    )
    assert result.success, result.errors[0].traceback
    created = fusion_session.tool_names(comp) - before

    scans = count_scans()
    listings = []
    for _ in range(args.repeat):
        load_context = LoadContext(host)
        load_context.get_plugins()
        scans.clear()
        start = time.perf_counter()
        containers = load_context.get_containers()
        listings.append(time.perf_counter() - start)
        assert len(containers) == args.count, len(containers)
    scans_per_listing = len(scans)

    ls_times = []
    for _ in range(args.repeat):
        start = time.perf_counter()
        list(ls())
        ls_times.append(time.perf_counter() - start)

    fusion_session.delete_tools(comp, created)

    from ayon_fusion.api.lib import get_fusion_module

    version = get_fusion_module().GetVersion()
    version = ".".join(str(int(version[key])) for key in (1, 2, 3, 4))
    print(f"Fusion {version}, {args.count} containers,"
          f" legacy loader: {args.legacy}, {args.repeat} runs")
    print(f"  LoadContext.get_containers: median"
          f" {statistics.median(listings) * 1000:.1f} ms,"
          f" min {min(listings) * 1000:.1f} ms,"
          f" {scans_per_listing} scans of the comp")
    print(f"  one scan, ls(): median"
          f" {statistics.median(ls_times) * 1000:.1f} ms")


if __name__ == "__main__":
    main()
