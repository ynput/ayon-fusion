"""Tests for the AYON context `FusionHost` stores in each comp.

Fusion is not needed, the comps are fakes. Run from the repository root
with `client`, ayon-core's `client` folder and its
`client/ayon_core/vendor/python` folder on `PYTHONPATH`:

    python -m pytest tests

"""
import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("AYON_MENU_LABEL", "AYON")

from ayon_fusion.api.pipeline import (  # noqa: E402
    COMP_CURRENT_CONTEXT_KEY,
    FusionHost,
)

WORKDIR = os.path.join(os.path.abspath(os.sep), "projects", "test", "work")
LAUNCH_WORKFILE = os.path.join(WORKDIR, "sh020", "tes_sh020_comp_v001.comp")
OTHER_WORKFILE = os.path.join(WORKDIR, "sh030", "tes_sh030_comp_v001.comp")
LAUNCH_ENV = {
    "AYON_PROJECT_NAME": "test",
    "AYON_FOLDER_PATH": "/shots/sh020",
    "AYON_TASK_NAME": "comp",
    "AYON_LAST_WORKFILE": LAUNCH_WORKFILE,
}


def _stored_context(folder_path, task_name="comp"):
    return {
        "project_name": "test",
        "folder_path": folder_path,
        "task_name": task_name,
    }


class FakeComp:
    def __init__(self, filepath, context=None):
        self._filepath = filepath
        self._data = {COMP_CURRENT_CONTEXT_KEY: context}

    def GetAttrs(self):
        return {"COMPS_FileName": self._filepath}

    def GetData(self, key):
        return self._data.get(key)

    def SetData(self, key, value):
        self._data[key] = value


class FakeFusion:
    def __init__(self, comps):
        self.comps = comps
        self.CurrentComp = comps[0]

    def GetCompList(self):
        return {
            float(index): comp
            for index, comp in enumerate(self.comps, start=1)
        }


class TestLaunchWorkfileContext(unittest.TestCase):
    def _run(self, comps, env):
        fusion = FakeFusion(comps)
        patch_env = mock.patch.dict(os.environ, env)
        patch_fusion = mock.patch.object(
            sys.modules["__main__"], "fusion", fusion, create=True
        )
        with patch_env, patch_fusion:
            host = FusionHost()
            host._set_launch_workfile_context()
            contexts = []
            for comp in comps:
                with host.current_comp(comp):
                    context = host.get_current_context()
                contexts.append((context["folder_path"], context["task_name"]))
        return contexts

    def test_copied_launch_workfile_gets_launch_context(self):
        launch_comp = FakeComp(
            LAUNCH_WORKFILE, _stored_context("/shots/sh010")
        )
        other_comp = FakeComp(OTHER_WORKFILE, _stored_context("/shots/sh030"))

        contexts = self._run([launch_comp, other_comp], LAUNCH_ENV)

        self.assertEqual(contexts[0], ("/shots/sh020", "comp"))
        self.assertEqual(contexts[1], ("/shots/sh030", "comp"))
        self.assertEqual(
            launch_comp.GetData(COMP_CURRENT_CONTEXT_KEY),
            _stored_context("/shots/sh020"),
        )

    def test_stored_context_kept_without_launch_workfile(self):
        launch_comp = FakeComp(
            LAUNCH_WORKFILE, _stored_context("/shots/sh010")
        )
        env = dict(LAUNCH_ENV, AYON_LAST_WORKFILE="")

        contexts = self._run([launch_comp], env)

        self.assertEqual(contexts[0], ("/shots/sh010", "comp"))


if __name__ == "__main__":
    unittest.main()
