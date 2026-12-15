"""Drive a running Fusion from a Python outside of Fusion.

Used by the scripts in this folder that test the load plugins in Fusion.
They work in Fusion's current comp. Tools are only added with the comp
locked: an unlocked comp opens a file browser for each new Loader.
"""
import argparse
import importlib.machinery
import importlib.util
import os
import sys

import __main__

REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..")
)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--fusion-dir",
        default=r"C:\Program Files\Blackmagic Design\Fusion 20",
        help="Fusion install folder, for its 'fusionscript.dll'.",
    )
    parser.add_argument("--ayon-core", required=True,
                        help="ayon-core 'client' folder of the load API.")
    parser.add_argument("--site-packages", required=True,
                        help="Python packages for ayon-core, e.g. ayon_api.")
    parser.add_argument("--project", default="test")


def setup(args):
    """Prepare sys.path, connect to Fusion and register the Fusion host.

    Returns:
        tuple[FusionHost, Any]: Registered host and the current comp.

    """
    sys.path.insert(0, args.ayon_core)
    sys.path.insert(
        0, os.path.join(args.ayon_core, "ayon_core", "vendor", "python")
    )
    sys.path.insert(0, os.path.join(REPO_ROOT, "client"))
    sys.path.append(args.site_packages)
    os.environ["AYON_PROJECT_NAME"] = args.project
    os.environ.setdefault("AYON_MENU_LABEL", "AYON")

    dll = os.path.join(args.fusion_dir, "fusionscript.dll")
    loader = importlib.machinery.ExtensionFileLoader("fusionscript", dll)
    spec = importlib.util.spec_from_loader("fusionscript", loader)
    bmd = importlib.util.module_from_spec(spec)
    loader.exec_module(bmd)
    fusion = bmd.scriptapp("Fusion", "127.0.0.1")
    if fusion is None:
        raise RuntimeError("No running Fusion found")
    print("Fusion:", fusion.GetAttrs()["FUSIONS_FileName"], flush=True)
    __main__.fusion = fusion
    __main__.app = fusion
    __main__.bmd = bmd

    comp = fusion.CurrentComp
    if comp.GetAttrs()["COMPS_FileName"]:
        raise RuntimeError(
            "The current comp is saved to a file, use an unsaved comp."
        )

    from ayon_core.pipeline import register_host
    from ayon_core.pipeline.load import register_load_plugin_path
    from ayon_fusion.api import FusionHost
    from ayon_fusion.api.pipeline import LOAD_PATH

    host = FusionHost()
    register_host(host)
    register_load_plugin_path(LOAD_PATH)
    return host, comp


def write_legacy_loaders(directory, ref, names):
    """Write legacy loader files of a git ref to a folder."""
    import subprocess

    for name in names:
        content = subprocess.check_output([
            "git", "-C", REPO_ROOT, "show",
            f"{ref}:client/ayon_fusion/plugins/load/{name}",
        ])
        with open(os.path.join(directory, name), "wb") as stream:
            stream.write(content)


def get_representation_ids(project_name, specs):
    """Representation ids of '(folder path, product, version, repre)'."""
    import ayon_api

    output = {}
    for spec in specs:
        folder_path, product_name, version, repre_name = spec
        folder = ayon_api.get_folder_by_path(project_name, folder_path)
        product = ayon_api.get_product_by_name(
            project_name, product_name, folder["id"]
        )
        version_entity = ayon_api.get_version_by_name(
            project_name, version, product["id"]
        )
        repre = ayon_api.get_representation_by_name(
            project_name, repre_name, version_entity["id"]
        )
        output[spec] = repre["id"]
    return output


def tool_names(comp):
    return {tool.Name for tool in comp.GetToolList(False).values()}


def delete_tools(comp, names):
    comp.Lock()
    try:
        for name in names:
            tool = comp.FindTool(name)
            if tool is not None:
                tool.Delete()
    finally:
        comp.Unlock()
