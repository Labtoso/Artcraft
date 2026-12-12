import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
discover = importlib.import_module("discover")
platforms = importlib.import_module("platforms")
publish = importlib.import_module("publish")
vendor = importlib.import_module("vendor_libs")


class PlatformRepairTest(unittest.TestCase):
    def setUp(self):
        self.app = {"id": "vectorcraft", "tag": "v0.25.3", "version": "0.25.3"}
        self.prior = {"upstream_tag": "v0.25.3", "version": "0.25.3", "debrand_rev": "4",
                      "assets": [{"name": "vectorcraft-0.25.3-windows-x64.msi", "sha256": "a" * 64},
                                 {"name": "vectorcraft-0.25.3-linux-x86_64.AppImage", "sha256": "b" * 64}]}
        self.item = dict(self.app, platforms=["macos"], repair=True, debrand_rev="4")
        self.mac = "vectorcraft-0.25.3-macos-universal.dmg"

    def test_only_missing_platform_is_planned(self):
        self.assertEqual(platforms.build_plan(self.app, self.prior, "4"), (["macos"], True))
        self.prior["assets"].append({"name": self.mac})
        self.assertEqual(platforms.build_plan(self.app, self.prior, "4"), ([], True))

    def test_new_release_revision_and_force_rebuild_all_platforms(self):
        full = (list(platforms.RUNNERS), False)
        self.assertEqual(platforms.build_plan(self.app, self.prior, "5"), full)
        self.assertEqual(platforms.build_plan(self.app, self.prior, "4", force=True), full)
        self.assertEqual(platforms.build_plan(dict(self.app, tag="v0.25.4", version="0.25.4"), self.prior, "4"), full)

    def test_no_build_for_failed_preparation(self):
        with tempfile.TemporaryDirectory() as root:
            patches = Path(root)
            self.assertEqual(platforms.matrix_for_prepared([self.item], patches), {"include": []})
            folder = patches / "patch-vectorcraft"
            folder.mkdir()
            (folder / "vectorcraft.patch").touch()
            jobs = platforms.matrix_for_prepared([self.item], patches)["include"]
            self.assertEqual([(job["app"]["id"], job["os"]["name"]) for job in jobs], [("vectorcraft", "macos")])

    def test_publisher_rechecks_release_and_artifacts(self):
        self.assertTrue(publish.publishable(self.item, self.prior, "4", [self.mac]))
        self.assertFalse(publish.publishable(self.item, self.prior, "4", []))
        self.assertFalse(publish.publishable(self.item, self.prior, "5", [self.mac]))
        self.assertFalse(publish.publishable(self.item, dict(self.prior, upstream_tag="v0.25.4"), "4", [self.mac]))
        self.assertFalse(publish.publishable(self.item, self.prior, "4", [self.prior["assets"][0]["name"]]))
        full = dict(self.item, platforms=list(platforms.RUNNERS), repair=False)
        self.assertTrue(publish.publishable(full, {}, "4", [a["name"] for a in self.prior["assets"]]))
        self.assertFalse(publish.publishable(full, {}, "4", [self.mac]))

    def test_repair_upload_is_append_only_and_resumes_identical_upload(self):
        expected = {a["name"]: "sha256:" + a["sha256"] for a in self.prior["assets"]}
        tags = ("vectorcraft-v0.25.3", "v0.25.3", "suite")
        with tempfile.TemporaryDirectory() as root:
            incoming = Path(root, self.mac)
            incoming.write_bytes(b"fixture")
            body = {**expected, self.mac: "sha256:" + publish.sha256(incoming)}
            with patch.object(publish, "current_digests", side_effect=[body, expected, expected]), patch.object(publish, "gh") as gh:
                publish.repair_uploads(tags, self.prior["assets"], [str(incoming)], ["SHA256SUMS"])
            calls = [call.args for call in gh.call_args_list]
            self.assertEqual([call[2] for call in calls], [tags[1], tags[2], tags[0]])
            self.assertTrue(all("--clobber" not in call for call in calls[:2]))
            self.assertEqual(calls[-1][-1], "SHA256SUMS")
            with patch.object(publish, "current_digests", side_effect=[expected, dict(expected, **{self.mac: "wrong"}), expected]), patch.object(publish, "gh") as gh:
                with self.assertRaises(RuntimeError):
                    publish.repair_uploads(tags, self.prior["assets"], [str(incoming)], ["SHA256SUMS"])
                gh.assert_not_called()

    def test_failed_macos_repair_changes_neither_release_nor_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "build").mkdir()
            (root / "build" / "discovered.json").write_text(json.dumps([self.app]))
            (root / "tools").mkdir()
            (root / "tools" / "DEBRAND_REV").write_text("4")
            state = root / "state.json"
            original = json.dumps({self.app["id"]: self.prior})
            state.write_text(original)
            with patch.multiple(publish, ROOT=str(root), HERE=str(root / "tools"), STATE=str(state)), patch.dict(publish.os.environ, {"MATRIX": json.dumps([self.item])}), patch.object(publish, "gh") as gh:
                self.assertEqual(publish.main(), 0)
                gh.assert_not_called()
            self.assertEqual(state.read_text(), original)
            self.assertIn("vectorcraft", (root / "build" / "failed.txt").read_text())

    def test_successful_repair_updates_manifest_without_replacing_old_checksums(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "build").mkdir()
            (root / "build" / "discovered.json").write_text(json.dumps([dict(self.app, name="VectorCraft", repo="vectorcraft")]))
            (root / "tools").mkdir()
            (root / "tools" / "DEBRAND_REV").write_text("4")
            state = root / "state.json"
            state.write_text(json.dumps({self.app["id"]: self.prior}))
            folder = root / "dist" / self.app["id"]
            folder.mkdir(parents=True)
            (folder / self.mac).write_bytes(b"fixture")
            expected = {a["name"]: "sha256:" + a["sha256"] for a in self.prior["assets"]}
            with patch.multiple(publish, ROOT=str(root), HERE=str(root / "tools"), STATE=str(state)), patch.dict(publish.os.environ, {"MATRIX": json.dumps([self.item])}), patch.object(publish, "current_digests", return_value=expected), patch.object(publish, "gh") as gh:
                self.assertEqual(publish.main(), 0)
                self.assertFalse(any("delete-asset" in call.args for call in gh.call_args_list))
            manifest = json.loads(state.read_text())[self.app["id"]]
            self.assertEqual(platforms.build_plan(self.app, manifest, "4"), ([], True))
            self.assertTrue(all(asset in manifest["assets"] for asset in self.prior["assets"]))
            suite_checksums = (root / "build" / "SHA256SUMS").read_text()
            app_checksums = (folder / "SHA256SUMS").read_text()
            self.assertEqual(suite_checksums, app_checksums)
            for asset in self.prior["assets"]:
                self.assertIn(f'{asset["sha256"]}  {asset["name"]}', suite_checksums)


class UpstreamCompatibilityTest(unittest.TestCase):
    def test_sibling_dependency_is_the_same_pinned_git_package(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "ui").mkdir()
            (root / "ui" / "Cargo.toml").write_text('[package]\nname="craft-ui"\n')
            (root / "Cargo.toml").write_text('[workspace.dependencies]\ncraft-ui={ path="ui", default-features=false }\n')
            config = '[dependencies]\ncraft-ui = { workspace = true, features = ["testing"], optional = true }\n'
            result = tomllib.loads(vendor.standalone_manifest(config, root, "abc123"))["dependencies"]["craft-ui"]
            self.assertEqual(result, {"git": vendor.LIBS, "rev": "abc123", "default-features": False, "optional": True, "features": ["testing"]})

    def test_signed_launcher_is_not_built_with_legacy_patcher(self):
        for feed, blocked in [("pub const FEED_URL: &str = \"https://example.test/release_info.json\";", False),
                              ("pub const FEED_SIGNATURE_URL: &str = SIGNATURE_URL;", True), (None, True)]:
            with patch.object(discover, "raw", return_value=feed):
                self.assertEqual(discover.launcher_uses_signed_catalog("v0.20.9"), blocked)


if __name__ == "__main__":
    unittest.main()
