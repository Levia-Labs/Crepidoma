using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// Read-only scan of the given folders for missing scripts and broken references in prefabs,
    /// scenes, ScriptableObjects, other serialized assets and their sub-assets:
    /// <c>-executeMethod Crepidoma.EditorTools.ReferenceScanCommand.Run --folder Assets/X
    /// [--folder ...] [--report FILE]</c>. The summary names the file types it did not read.
    /// Scenes open as preview scenes, so the loaded hierarchy is untouched. Nothing is repaired
    /// or saved.
    /// </summary>
    public static class ReferenceScanCommand
    {
        public static void Run() => CommandRunner.Run("references", Execute);

        public static CommandResult Execute(string[] commandLine)
        {
            Arguments arguments = Arguments.Parse(
                commandLine,
                new[] { "folder", "report" },
                Array.Empty<string>()
            );
            string[] folders = ProjectPaths.Folders(arguments);
            var findings = new List<string>();
            ILookup<AssetKind, string> assets = Assets(folders);

            foreach (string path in assets[AssetKind.Prefab])
                InspectPrefab(path, findings);

            foreach (string path in assets[AssetKind.Scene])
                InspectScene(path, findings);

            foreach (string path in assets[AssetKind.Data])
                InspectData(path, findings);

            CommandResult result = ReferenceScan.Verdict(
                assets[AssetKind.Prefab].Count(),
                assets[AssetKind.Scene].Count(),
                assets[AssetKind.Data].Count(),
                findings,
                assets[AssetKind.Skipped].ToList()
            );
            result.ReportPath = ProjectPaths.ReportPath(arguments);
            return result;
        }

        private static ILookup<AssetKind, string> Assets(string[] folders) =>
            AssetDatabase
                .FindAssets(string.Empty, folders)
                .Select(AssetDatabase.GUIDToAssetPath)
                .Distinct()
                .Where(path => !AssetDatabase.IsValidFolder(path))
                .OrderBy(path => path, StringComparer.Ordinal)
                .ToLookup(path =>
                    ReferenceScan.Kind(
                        path,
                        AssetDatabase.GetImporterType(path)?.Name == "NativeFormatImporter",
                        IsYaml(path)
                    )
                );

        private static bool IsYaml(string path)
        {
            string file = FileUtil.GetPhysicalPath(path);

            if (!File.Exists(file))
                return false;

            using FileStream stream = File.OpenRead(file);
            var head = new byte[5];

            return stream.Read(head, 0, head.Length) == head.Length
                && System.Text.Encoding.ASCII.GetString(head) == "%YAML";
        }

        private static void InspectPrefab(string path, List<string> findings)
        {
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(path);

            if (!prefab)
            {
                findings.Add($"{path}: cannot be loaded");
                return;
            }

            ReferenceScan.Inspect(prefab, path, findings);
            // A missing script of a component is null here too, and already reported above.
            Object[] others = AssetDatabase
                .LoadAllAssetsAtPath(path)
                .Where(item => item)
                .ToArray();
            ReferenceScan.InspectAsset(others, path, findings);
        }

        private static void InspectData(string path, List<string> findings)
        {
            Object[] objects = AssetDatabase.LoadAllAssetsAtPath(path);

            if (objects.Length == 0)
                findings.Add($"{path}: cannot be loaded");
            else
                ReferenceScan.InspectAsset(objects, path, findings);
        }

        private static void InspectScene(string path, List<string> findings)
        {
            Scene scene;

            try
            {
                scene = EditorSceneManager.OpenPreviewScene(path);
            }
            catch (Exception e)
            {
                findings.Add($"{path}: cannot be opened: {e.Message}");
                return;
            }

            try
            {
                foreach (GameObject root in scene.GetRootGameObjects())
                    ReferenceScan.Inspect(root, path, findings);
            }
            finally
            {
                EditorSceneManager.ClosePreviewScene(scene);
            }
        }
    }
}
